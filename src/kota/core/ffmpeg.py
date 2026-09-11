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

``Popen`` + polling corto, no ``subprocess.run(timeout=...)`` (change
``cancelacion-real-mata-proceso``)
--------------------------------------------------------------------------------
Hasta acá alcanzaba con ``subprocess.run(timeout=...)``: internamente hace
``Popen`` + ``wait(timeout=...)`` y mata el proceso si vence — cubría "todo
llamado a FFmpeg tiene un timeout obligatorio" (el problema original del
boceto ``videofacil``: un proceso colgado que nadie notaba salvo mirando el
Administrador de tareas). Pero es **bloqueante**: no hay forma de pedirle
que aborte *antes* de que venza el timeout, y eso es justo lo que hace falta
para que "Cancelar" en la interfaz sea inmediato en vez de esperar hasta
:data:`~kota.core.render.TIMEOUT_POR_TOMA` (60s) a que la toma en curso
termine sola.

La solución es quedarse con la referencia del proceso (``Popen``) y hacer
polling corto (:data:`_INTERVALO_DE_POLLING`, ~150ms) con
``communicate(timeout=...)`` en vez de un único ``wait``/``communicate``
bloqueante: cada vuelta del polling chequea tanto el ``cancelar`` opcional
como el timeout total, y si cualquiera de los dos corresponde, mata el
proceso (:func:`_matar_proceso`: ``terminate()``, con ``kill()`` de
respaldo si no murió en :data:`_MARGEN_ANTES_DE_KILL`) antes de levantar la
excepción. Se eligió esto (polling desde el mismo hilo que llama, sin
``multiprocessing`` ni manejo de señales POSIX) porque alcanza: en Windows
no hay señales reales y ``Popen.terminate()``/``kill()`` ya usan
``TerminateProcess``, que mata ``ffmpeg.exe`` de forma confiable (verificado
corriendo un proceso real y chequeando ``Popen.poll()`` después, ver
``tests/test_ffmpeg.py``); no hace falta que ningún otro módulo del núcleo
sepa qué es un ``Popen`` — ``ejecutar_ffmpeg`` sigue siendo el único lugar
que lo toca.
"""

from __future__ import annotations

import shutil
import subprocess
import threading
import time
from functools import lru_cache
from pathlib import Path

from kota.core.errores import ErrorDeSistema, ErrorDeUsuario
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

_INTERVALO_DE_POLLING = 0.15
"""Segundos entre cada chequeo de ``cancelar``/timeout mientras el proceso de
FFmpeg está corriendo (ver "``Popen`` + polling corto..." en el docstring del
módulo). Corto para que cancelar se sienta inmediato, pero no tan corto como
para gastar CPU en el polling mismo."""

_MARGEN_ANTES_DE_KILL = 2.0
"""Segundos que se le dan a ``Popen.terminate()`` para que el proceso salga
solo antes de escalar a ``Popen.kill()`` (ver :func:`_matar_proceso`)."""

RENDER_CANCELADO = "render_cancelado"
"""``codigo`` del :class:`~kota.core.errores.ErrorDeUsuario` que levanta
:func:`ejecutar_ffmpeg` cuando ``cancelar`` se activa mientras el proceso
está corriendo. :mod:`kota.core.render` usa el mismo código (lo importa de
acá) cuando la cancelación se detecta *entre* tomas, para que quien atrapa
el error no tenga que distinguir dónde se originó la cancelación."""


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


def _matar_proceso(proceso: subprocess.Popen[bytes]) -> bytes:
    """Mata un proceso de FFmpeg en curso y devuelve el ``stderr`` acumulado hasta ese punto.

    ``terminate()`` primero (en Windows, ``TerminateProcess`` — no hay
    señales POSIX reales en ese SO, pero es el mecanismo estándar y alcanza
    para matar ``ffmpeg.exe`` de forma confiable); si no murió dentro de
    :data:`_MARGEN_ANTES_DE_KILL`, ``kill()`` lo fuerza (en Windows es lo
    mismo que ``terminate()``; en POSIX manda ``SIGKILL``). Se usa
    ``communicate()`` en vez de ``wait()`` a secas para drenar los pipes de
    ``stdout``/``stderr`` — sin eso, un proceso que todavía tiene algo para
    escribir en un pipe lleno puede no llegar a salir nunca.
    """
    proceso.terminate()
    try:
        _, stderr = proceso.communicate(timeout=_MARGEN_ANTES_DE_KILL)
    except subprocess.TimeoutExpired:
        proceso.kill()
        _, stderr = proceso.communicate()
    return stderr or b""


def ejecutar_ffmpeg(
    argumentos: list[str],
    *,
    timeout: float = TIMEOUT_POR_DEFECTO,
    cwd: Path | None = None,
    cancelar: threading.Event | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Arma el comando completo de FFmpeg, lo loguea y lo ejecuta con timeout y cancelación.

    El comando siempre empieza con ``-y`` (sobrescribir el destino sin
    preguntar: acá no hay una terminal interactiva del lado del usuario para
    responder "s/n") y ``-loglevel error`` (silencia el progreso normal de
    FFmpeg, que es ruido en nuestros logs; los propios errores de FFmpeg
    siguen saliendo por stderr y son los que terminan en el mensaje de
    :class:`~kota.core.errores.ErrorDeSistema` si algo falla).

    Internamente usa ``Popen`` con polling corto (ver "``Popen`` + polling
    corto..." en el docstring del módulo) en vez de un único
    ``communicate(timeout=...)`` bloqueante, para poder chequear ``cancelar``
    mientras el proceso corre.

    Args:
        argumentos: Los argumentos de FFmpeg *después* de ``-y -loglevel error``
            (entradas, filtros, salida). No incluyan la ruta del ejecutable.
        timeout: Segundos antes de matar el proceso. Ver :data:`TIMEOUT_POR_DEFECTO`.
        cwd: Directorio de trabajo del proceso (por ejemplo la carpeta
            temporal del render, para que rutas relativas de un archivo de
            lista de ``concat`` resuelvan ahí). ``None`` usa el cwd actual.
        cancelar: Si no es ``None``, se chequea en cada vuelta del polling
            (cada :data:`_INTERVALO_DE_POLLING`); apenas ``cancelar.is_set()``
            es verdadero se mata el proceso (:func:`_matar_proceso`) y se
            levanta :class:`~kota.core.errores.ErrorDeUsuario`. ``None`` (el
            default) es el comportamiento de siempre: solo el ``timeout``
            puede cortar la ejecución.

    Returns:
        El ``CompletedProcess`` con ``returncode == 0``.

    Levanta:
        ErrorDeUsuario: con ``codigo=`` :data:`RENDER_CANCELADO` si
            ``cancelar`` se activó mientras el proceso corría. No es un
            ``ErrorDeSistema`` porque no es una falla: es lo que el usuario
            pidió.
        ErrorDeSistema: con ``codigo="ffmpeg_timeout"`` si el proceso no
            terminó dentro de ``timeout``; con ``codigo="ffmpeg_fallo"`` si
            terminó con un código de salida distinto de 0. En los dos casos
            el mensaje incluye la cola de ``stderr`` (recortada, ver
            :data:`_LARGO_MAXIMO_STDERR`) para poder diagnosticar sin volver
            a correr el comando.
    """
    comando = [str(encontrar_ffmpeg()), "-y", "-loglevel", "error", *argumentos]
    logger.debug("Comando ffmpeg: %s", subprocess.list2cmdline(comando))

    proceso = subprocess.Popen(
        comando,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    inicio = time.monotonic()
    while True:
        try:
            stdout, stderr = proceso.communicate(timeout=_INTERVALO_DE_POLLING)
            break
        except subprocess.TimeoutExpired:
            pass

        if cancelar is not None and cancelar.is_set():
            _matar_proceso(proceso)
            logger.info("FFmpeg cancelado por el usuario (pid %s).", proceso.pid)
            raise ErrorDeUsuario("El render se canceló.", codigo=RENDER_CANCELADO)

        if time.monotonic() - inicio >= timeout:
            stderr_parcial = _matar_proceso(proceso)
            raise ErrorDeSistema(
                f"FFmpeg no terminó en {timeout:.0f} s y se canceló.\n"
                f"{_recortar_stderr(stderr_parcial)}",
                codigo="ffmpeg_timeout",
            )

    if proceso.returncode != 0:
        raise ErrorDeSistema(
            f"FFmpeg terminó con código {proceso.returncode}.\n{_recortar_stderr(stderr)}",
            codigo="ffmpeg_fallo",
        )

    return subprocess.CompletedProcess(comando, proceso.returncode, stdout, stderr)
