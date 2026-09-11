"""Efectos de sonido (SFX) sintetizados con FFmpeg puro (change ``doodle-sonidos``).

Por qué síntesis y no una biblioteca CC0 descargada (**decisión mía, a revisar**)
--------------------------------------------------------------------------------
``PLAN.md`` pedía una biblioteca CC0 de pop/whoosh/lápiz (Kenney.nl u otra
fuente). Se evaluó y se descartó para este change: las URLs de descarga
directa son frágiles de verificar sin curarlas a mano, y "qué sonido se
siente bien" es una decisión de gusto que el usuario debería poder escuchar y
aprobar, no algo para elegir a ciegas con el usuario ausente. En su lugar,
este módulo genera los WAV con filtros de audio de FFmpeg puro (``sine``,
``anoisesrc``, ``afade``/``highpass``/``lowpass`` — todos verificados
presentes en el binario que empaqueta Kota, igual que :mod:`kota.core.render`
verifica ``noise``/``vignette`` para la textura de "papel"). Ventajas:
reproducible (mismo comando, mismo WAV, sin red), sin riesgo de licencia, y
**no cambia la interfaz** el día que se reemplace por una grabación CC0 real:
lo único que consume el resto del código es una ruta a un ``.wav`` corto —a
:func:`obtener_pop_cacheado` (o al resultado de :func:`generar_pop`) le da
igual si ese archivo vino de síntesis o de un archivo grabado.

Son placeholders sonoros honestos, no el sonido final: los parámetros de
:func:`generar_pop`/:func:`generar_whoosh`/:func:`generar_lapiz` (frecuencia,
curva de volumen) son la aproximación más simple que "suena a lo que
describe" (un blip corto, un soplido, un rasguño), sin pretender imitar una
grabación real.

Qué está conectado al render y qué no (alcance de este change)
--------------------------------------------------------------------------------
De los tres eventos de sonido que describe ``PLAN.md``, solo **pop** tiene
hoy un disparador real: :mod:`kota.core.render` ya sabe qué tomas tienen
imagen (``doodle-movimiento`` activa el efecto visual "pop y zoom" en la
entrada de cada una). :mod:`kota.core.render` (:class:`~kota.core.render.AjustesDeSonido`)
y :mod:`kota.estilos.catalogo` conectan ``generar_pop``/``obtener_pop_cacheado``
de punta a punta.

``whoosh`` (:func:`generar_whoosh`) y ``lapiz`` (:func:`generar_lapiz`) se
generan igual (funciones ya armadas, wav válido, cacheado) pero **no están
enganchados a ningún evento del render ni a ningún preset**:

- ``whoosh`` sería para las transiciones entre tomas, pero
  ``doodle-transiciones`` (el change que define qué *es* una transición
  horneada) todavía no existe — sonorizar el corte de ``concat`` de cada toma
  sería inventar un evento que hoy no es una transición real, solo un corte.
  El gancho queda listo (:func:`generar_whoosh`, misma forma que
  :func:`generar_pop`) para que ese change futuro lo enchufe sin cambiar esta
  función.
- ``lapiz`` sería para los revelados progresivos de ``spike-escenas-progresivas``,
  que tampoco existe. Mismo criterio: la función está lista, sin ningún
  llamador que la dispare.

Caché en disco, no una regeneración por render
--------------------------------------------------------------------------------
Generar un WAV de ~200ms con FFmpeg es barato (una sola invocación,
milisegundos), pero no hay motivo para pagarlo en cada render si el
resultado es siempre el mismo comando con los mismos parámetros. Por eso
:func:`obtener_pop_cacheado` (y las dos funciones análogas) escriben el WAV
una sola vez bajo una carpeta de caché y, si ya existe, lo reusan tal cual —
mismo criterio que :func:`kota.core.ffmpeg.encontrar_ffmpeg` cachea la
ubicación del binario.

Por qué esta carpeta de caché vive bajo la raíz de datos y no en ``assets/``
del repo (**decisión mía, a revisar**)
--------------------------------------------------------------------------------
Dos opciones razonables: (a) generar el WAV una vez a mano y commitearlo en
``assets/`` (determinístico, versionado, como
``assets/fuentes/PatrickHand-Regular.ttf``), o (b) generarlo en runtime y
cachearlo bajo :func:`kota.core.rutas.raiz_de_datos` (no versionado, como la
caché de voz). Se eligió (b): el WAV sale 100% del comando de FFmpeg (no hay
"curación a mano" que preservar versionada, a diferencia de la fuente
vendorizada, que sí es un archivo de terceros con su propia licencia), así
que commitearlo solo ahorraría los ~15KB y los milisegundos de la primera
generación a costa de un binario más en el repo. Sigue el mismo patrón que
:func:`kota.core.rutas.carpeta_de_cache_de_voz`: datos derivados, no fuente.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from kota.core.ffmpeg import ejecutar_ffmpeg
from kota.core.registro import obtener_logger

logger = obtener_logger(__name__)

TASA_DE_MUESTREO_SFX = 44100
"""Frecuencia de muestreo de los WAV generados. 44.1kHz es el estándar de
audio (el mismo que usan los proveedores de voz de Kota), y estos clips son
demasiado cortos para que una tasa más baja ahorre algo perceptible."""

POP_DURACION_SEGUNDOS = 0.18
POP_FRECUENCIA_HZ = 900
"""El "pop": un tono corto (:data:`POP_DURACION_SEGUNDOS`, ~180ms) con ataque
rápido (8ms) y caída rápida (150ms) — un "blip" perceptible pero que no se
siente como una nota musical sostenida. La frecuencia (900Hz) es un punto
medio "agudo pero no chillón", elegido a oído sobre el WAV generado, no
medido contra una referencia real.

Envolvente corregida (bug real, encontrado midiendo RMS, no leyendo código):
la versión original tenía el ``afade`` de salida arrancando a los 30ms y
durando 150ms de los 180ms totales — es decir, ~83% del clip era caída de
volumen. El RMS promediado sobre todo el clip terminaba siendo tan bajo
(~335 de 32767 con ``volumen_sfx=0.18`` de entonces) que sumado a una
narración ya normalizada a -16 LUFS era indistinguible del ruido de
medición: `pop_activado=True` no tenía ningún efecto audible real, pese a
que el filtergraph corría sin errores. La meseta a volumen pleno se estiró
de 22ms a ~92ms (``afade`` de salida ahora arranca a los 100ms) para que el
promedio se acerque más al pico, y :data:`VOLUMEN_SFX_POP_POR_DEFECTO` subió
de 0.18 a 0.35 — verificado con la misma medición aislada del filtro (ver
:mod:`tests.test_sonidos`/``tests/test_render.py``), sin llegar a clipear."""

WHOOSH_DURACION_SEGUNDOS = 0.35
"""El "whoosh": ruido rosa (más grave que el blanco, más parecido a un
soplido de aire) filtrado en banda (500Hz-6kHz) con una envolvente de
entrada/salida suave (80ms/200ms) — sin punto de disparo real todavía, ver
el docstring del módulo."""

LAPIZ_DURACION_SEGUNDOS = 0.22
"""Lápiz/trazo: ruido "brown" (más grave y áspero que el rosa) con un
``highpass`` agresivo (1.2kHz) para dejar solo la parte "rasposa" del
espectro — sin punto de disparo real todavía, ver el docstring del módulo."""

NOMBRE_ARCHIVO_POP = "pop.wav"
NOMBRE_ARCHIVO_WHOOSH = "whoosh.wav"
NOMBRE_ARCHIVO_LAPIZ = "lapiz.wav"


def _generar_wav_sintetico(entrada_lavfi: str, destino: Path, *, filtros_de_audio: str) -> Path:
    """Corre un ``lavfi`` de entrada + filtros de audio y escribe el WAV resultante.

    Compartida por :func:`generar_pop`/:func:`generar_whoosh`/:func:`generar_lapiz`:
    las tres son "una fuente ``lavfi`` (``sine``/``anoisesrc``) + una cadena de
    filtros de ``-af``", así que el único diferencial de cada una es esa
    cadena. Mono (``-ac 1``): un SFX no necesita estéreo, y mono simplifica
    la mezcla en :func:`kota.core.render.mezclar_audio` (no hay que decidir
    cómo repartir canales).
    """
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    argumentos = [
        "-f",
        "lavfi",
        "-i",
        entrada_lavfi,
        "-af",
        filtros_de_audio,
        "-ac",
        "1",
        "-ar",
        str(TASA_DE_MUESTREO_SFX),
        str(destino),
    ]
    ejecutar_ffmpeg(argumentos)
    logger.debug("SFX sintetizado: %s", destino)
    return destino


def generar_pop(destino: Path) -> Path:
    """Genera el WAV de "pop" (ver :data:`POP_DURACION_SEGUNDOS`/:data:`POP_FRECUENCIA_HZ`).

    El único de los tres eventos con disparador real hoy (ver el docstring
    del módulo): cada toma con imagen, cuando el preset activa
    :attr:`~kota.core.render.AjustesDeSonido.pop_activado`.
    """
    entrada = (
        f"sine=frequency={POP_FRECUENCIA_HZ}:duration={POP_DURACION_SEGUNDOS}:"
        f"sample_rate={TASA_DE_MUESTREO_SFX}"
    )
    filtros = "afade=t=in:st=0:d=0.008,afade=t=out:st=0.1:d=0.08"
    return _generar_wav_sintetico(entrada, destino, filtros_de_audio=filtros)


def generar_whoosh(destino: Path) -> Path:
    """Genera el WAV de "whoosh" (ver :data:`WHOOSH_DURACION_SEGUNDOS`).

    Sin ningún llamador todavía en este change (ver "Qué está conectado..."
    en el docstring del módulo) — preparado para ``doodle-transiciones``.
    """
    entrada = (
        f"anoisesrc=color=pink:duration={WHOOSH_DURACION_SEGUNDOS}:"
        f"sample_rate={TASA_DE_MUESTREO_SFX}"
    )
    filtros = "highpass=f=500,lowpass=f=6000,afade=t=in:st=0:d=0.08,afade=t=out:st=0.15:d=0.20"
    return _generar_wav_sintetico(entrada, destino, filtros_de_audio=filtros)


def generar_lapiz(destino: Path) -> Path:
    """Genera el WAV de "lápiz/trazo" (ver :data:`LAPIZ_DURACION_SEGUNDOS`).

    Sin ningún llamador todavía en este change (ver "Qué está conectado..."
    en el docstring del módulo) — preparado para ``spike-escenas-progresivas``.
    """
    entrada = (
        f"anoisesrc=color=brown:duration={LAPIZ_DURACION_SEGUNDOS}:"
        f"sample_rate={TASA_DE_MUESTREO_SFX}"
    )
    filtros = "highpass=f=1200,afade=t=in:st=0:d=0.02,afade=t=out:st=0.1:d=0.12"
    return _generar_wav_sintetico(entrada, destino, filtros_de_audio=filtros)


def _obtener_cacheado(
    carpeta_cache: Path, nombre_archivo: str, generador: Callable[[Path], Path]
) -> Path:
    """Devuelve ``carpeta_cache / nombre_archivo``, generándolo con ``generador`` si falta.

    No regenera si el archivo ya existe (ver "Caché en disco..." en el
    docstring del módulo) — el chequeo es ``Path.is_file()``, sin validar el
    contenido: si alguien lo borra o lo reemplaza a mano por una grabación
    real, esta función respeta ese archivo y no lo pisa.
    """
    carpeta_cache = Path(carpeta_cache)
    carpeta_cache.mkdir(parents=True, exist_ok=True)
    destino = carpeta_cache / nombre_archivo
    if not destino.is_file():
        generador(destino)
    return destino


def obtener_pop_cacheado(carpeta_cache: Path) -> Path:
    """El WAV de "pop", generándolo la primera vez y reusándolo después."""
    return _obtener_cacheado(carpeta_cache, NOMBRE_ARCHIVO_POP, generar_pop)


def obtener_whoosh_cacheado(carpeta_cache: Path) -> Path:
    """El WAV de "whoosh" cacheado. Sin llamador todavía (ver el docstring del módulo)."""
    return _obtener_cacheado(carpeta_cache, NOMBRE_ARCHIVO_WHOOSH, generar_whoosh)


def obtener_lapiz_cacheado(carpeta_cache: Path) -> Path:
    """El WAV de "lápiz" cacheado. Sin llamador todavía (ver el docstring del módulo)."""
    return _obtener_cacheado(carpeta_cache, NOMBRE_ARCHIVO_LAPIZ, generar_lapiz)
