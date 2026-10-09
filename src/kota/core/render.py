"""Ejecuta un :class:`~kota.core.plan_de_render.PlanDeRender` de punta a punta con FFmpeg.

Qué es esta capa (change ``core-ejecutor-ffmpeg``)
--------------------------------------------------------------------------------
``core-plan-de-render`` decide *qué* va en cada cuadro sin tocar FFmpeg; este
módulo lo *ejecuta*: por cada :class:`~kota.core.plan_de_render.PlanDeToma`
genera un clip (imagen + zoom + subtítulos quemados), une los clips sin
recomprimir y mezcla la narración con la música. El resultado es el MP4
final que ve el usuario.

Paralelismo medido, no por fórmula mágica (change ``medir-y-paralelizar``)
--------------------------------------------------------------------------------
El boceto anterior usaba ``min(4, cpu_count()//2)`` workers sin medir nada;
en una máquina de 16 hilos eso son 4. Acá se midió primero: 25 tomas en
secuencia (1280×720) tardan ~13.0 s de wall-clock en la fase de render,
~0.52 s por toma. Cada toma es un proceso ``ffmpeg`` aparte, así que un
``ThreadPoolExecutor`` alcanza (el GIL no es el cuello: el trabajo pesado
ocurre fuera del proceso Python) — no hace falta ``multiprocessing``. El
número óptimo de ``max_workers`` no tiene una fórmula cerrada porque
depende de cuántos hilos usa ``libx264`` internamente por proceso, así que
queda **expuesto como parámetro** (:func:`renderizar`) en vez de
hardcodeado, para medir con ``scripts/medir_render.py`` en vez de adivinar.
Sobresuscripción: con muchos workers en paralelo, si cada ``libx264``
también usa todos los núcleos internamente, compiten entre sí; por eso
:func:`renderizar_toma` acepta ``hilos_de_encoder`` (``-threads N`` de
FFmpeg) para acotar los hilos internos por proceso cuando hay varios
workers activos. Tampoco se toca el supersampling: cada toma escala a 2×
antes de aplicar ``zoompan`` (ver
:data:`SUPERSAMPLE`) porque ``zoompan`` redondea a píxel entero (Hecho 1.4 de
``PLAN.md``) y bajar eso ahora sería la optimización equivocada, en el
change equivocado.

Un ``.ass`` por toma, no uno global (decisión de este change, documentada acá
porque el diseño de ``core-plan-de-render`` no la tomó por ella)
--------------------------------------------------------------------------------
:class:`~kota.core.plan_de_render.PlanDeRender` guarda los subtítulos con
tiempos **absolutos** (segundos desde el inicio del video entero), pero cada
toma se renderiza como un archivo de video independiente que, para FFmpeg,
empieza en el cuadro 0 — el filtro ``ass=`` no tiene forma de decirle "este
archivo arranca en el segundo 47 del video real". Dos salidas posibles:
(a) un único ``.ass`` global y recortar/desplazar con opciones del filtro, o
(b) un ``.ass`` chico por toma con los tiempos ya restados al ``inicio`` de
esa toma. Se eligió (b) (:func:`_ass_de_la_toma`): el filtro ``ass=`` no
expone una opción de desplazamiento de tiempo confiable entre versiones de
FFmpeg, mientras que restar ``toma.inicio`` a cada :class:`PlanDeSubtitulo`
que cae dentro de la ventana ``[inicio, fin)`` de la toma es aritmética que
ya vive en este módulo. El costo es archivos ``.ass`` de sobra (uno por
escena en vez de uno solo), que a esta escala (unas pocas KB cada uno) es
irrelevante frente a la simplicidad de no depender de un flag de FFmpeg
frágil.

``-framerate`` en la imagen de entrada: el cuadro que faltaba a 30 fps
--------------------------------------------------------------------------------
Encontrado corriendo el primer render real de punta a punta (change
``cli-kota``): el demuxer de imagen de FFmpeg asume **25 fps** si no se le dice
otra cosa, así que ``-loop 1 -t <duración>`` generaba ``25 × duración`` cuadros
de entrada. Con ``zoompan`` en ``d=1`` (un cuadro de salida por cuadro de
entrada), pedir ``-frames:v`` más que eso no los inventa: a
:data:`~kota.core.plan_de_render.FPS_POR_DEFECTO` (30) cada toma con imagen
salía con 25/30 de los cuadros del plan —un 17% más corta— y la narración, que
sí duraba lo planeado, quedaba corrida contra las imágenes. A ``fps=10`` (el
que usan los tests) el bug es invisible, porque 25 cuadros de entrada alcanzan y
sobran y ``-frames:v`` recorta el exceso: por eso hacía falta un render real
para verlo. La salida es pasarle ``-framerate <fps>`` a la entrada para que el
demuxer produzca cuadros al mismo ritmo que la salida; ``-frames:v`` sigue
siendo el que fija la cantidad exacta.

``fontsdir`` del filtro ``ass=``, no ``fontconfig`` del sistema (change
``doodle-textura-y-subtitulos``)
--------------------------------------------------------------------------------
La fuente manuscrita vendorizada (``assets/fuentes/PatrickHand-Regular.ttf``,
ver :mod:`kota.core.subtitulos_ass`) no está instalada en el sistema
operativo, y el proveedor de fuentes que usa ``libass`` en este build
(``directwrite`` con GDI en Windows) resuelve nombres de familia contra las
fuentes instaladas — sin ayuda cae en silencio a ``ArialMT``, verificado
corriendo FFmpeg de verdad con ``-loglevel verbose`` (``fontselect: (Patrick
Hand, 400, 0) -> ArialMT``). La opción del filtro ``ass=`` que arregla esto es
``fontsdir=<carpeta>`` (:func:`renderizar_toma` la agrega cuando
:attr:`AjustesDeSubtitulos.carpeta_de_fuentes` no es ``None``): con eso,
``fontselect`` resuelve ``PatrickHand-Regular`` de verdad, confirmado
comparando el frame renderizado. La alternativa —instalar la fuente en la
caché de ``fontconfig`` del sistema (``fc-cache``, o copiarla a
``C:\\Windows\\Fonts``)— se descartó: tocaría el sistema del usuario en cada
instalación/render, mientras que ``fontsdir`` es una opción del proceso de
FFmpeg que no deja nada instalado.

Textura de "papel": filtros, no una imagen (change ``doodle-textura-y-subtitulos``)
--------------------------------------------------------------------------------
:class:`AjustesDeTextura` no usa ningún archivo de imagen de textura —eso
sería otro asset a conseguir y vendorizar, fuera del alcance de este
change—: ``noise`` (grano) + ``vignette`` (oscurecimiento suave en las
esquinas), dos filtros estándar del FFmpeg empaquetado (verificados con
``ffmpeg -filters``), aproximan el efecto "papel viejo" a costo bajo. Se
aplican en el filtergraph de **cada toma** (no como una pasada extra de
overlay sobre el video ya unido) porque es lo más simple que no toca
``unir_tomas``/``mezclar_audio``: una sola pasada de ``ffmpeg`` por toma
sigue alcanzando, sin un segundo paso de composición ni un video intermedio
más. El orden en el filtergraph es movimiento -> textura -> subtítulos: la
textura queda "debajo" del texto quemado, para que el grano no reduzca la
legibilidad del subtítulo (pedido explícito: "intensidad razonable, que siga
siendo legible").

Rutas con espacios/paréntesis y el escape del filtergraph en Windows
--------------------------------------------------------------------------------
Un ``.ass`` que Kota escribe siempre bajo ``KOTA_DATOS`` puede terminar en
una ruta con espacios (``C:\\Users\\Usuario Ejemplo\\...``) o, en el nombre
del proyecto, con paréntesis. El filtergraph de FFmpeg usa ``:`` para separar
opciones y ``\\`` como escape, así que una ruta de Windows tal cual
(``C:\\...``) rompe el parseo en la primera letra de unidad. La función
:func:`_ruta_para_filtro` reemplaza ``\\`` por ``/`` (FFmpeg acepta rutas con
``/`` en Windows) y escapa el ``:`` restante (el de la unidad) con ``\\:``,
y todo el resultado va entre comillas simples para que los espacios no
partan la opción en dos. La lista de ``concat`` tiene su **propio** escapado,
distinto (ver :func:`_ruta_para_lista_concat`): ahí el formato es
``file 'ruta'`` y solo hace falta escapar ``\\`` y ``'`` literales, sin tocar
``:`` ni convertir separadores.
"""

from __future__ import annotations

import random
import shutil
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from kota.core.errores import ErrorDeSistema, ErrorDeUsuario
from kota.core.ffmpeg import RENDER_CANCELADO, ejecutar_ffmpeg
from kota.core.imagenes import es_video
from kota.core.plan_de_render import PlanDeRender, PlanDeSubtitulo, PlanDeToma
from kota.core.registro import obtener_logger
from kota.core.sonidos import obtener_pop_cacheado
from kota.core.subtitulos_ass import (
    ALTO_16_9,
    ANCHO_16_9,
    FUENTE_POR_DEFECTO,
    generar_ass,
)

logger = obtener_logger(__name__)

SUPERSAMPLE = 2
"""Multiplicador de resolución antes de ``zoompan`` (ver el docstring del
módulo). ``2`` es lo que ya usaba el boceto; no se toca acá."""

ZOOM_INCREMENTO_POR_CUADRO = 0.0008
ZOOM_MAXIMO = 1.15
"""Parámetros por defecto del modo de movimiento "zoom suave": un acercamiento
lineal y constante. Con ``FPS_POR_DEFECTO=30`` una toma de 5 s (150 cuadros)
llega a zoom ×1.12: perceptible pero no mareante."""

MODO_ZOOM_SUAVE = "zoom_suave"
MODO_POP_Y_ZOOM = "pop_y_zoom"
"""Los dos modos de movimiento que soporta :func:`renderizar_toma` (change
``doodle-movimiento``, ``PLAN.md`` sección 2 "Qué significa doodle en Kota").
``zoom_suave`` es el modo original de este módulo (acercamiento constante,
sin variación); ``pop_y_zoom`` le agrega, sobre la misma base de zoompan, los
tres efectos doodle: entrada "pop" con rebote, cadencia a dos (on twos) y
sacudida en las tomas de énfasis. Viven acá (no en :mod:`kota.estilos.preset`)
para que ese módulo los importe y no al revés — la flecha de dependencias va
de ``estilos`` a ``core``, nunca al revés (ver ``tests/test_import_smoke.py``:
``core`` no puede importar ``estilos``)."""

POP_CUADRO_PICO = 3
POP_CUADROS = 8
POP_ZOOM_INICIAL = 0.92
POP_ZOOM_PICO = 1.03
"""Curva del "pop" de entrada (``PLAN.md``: "escala 0,92 → 1,03 → 1,0 en ~8
cuadros"): sube de :data:`POP_ZOOM_INICIAL` a :data:`POP_ZOOM_PICO` en los
primeros :data:`POP_CUADRO_PICO` cuadros y se asienta en ``1.0`` en el resto
de :data:`POP_CUADROS`. Es una curva lineal a trozos (no una curva de rebote
"de verdad", con overshoot amortiguado tipo resorte): alcanza para dar la
sensación de "aparece" pedida y es la expresión más simple de escribir con
``if()``/``lt()`` en el filtergraph de ``zoompan``, que es lo que
:func:`_construir_expresion_de_zoom` arma."""

SACUDIDA_CUADROS_MINIMO = 4
SACUDIDA_CUADROS_MAXIMO = 6
SACUDIDA_MAGNITUD_MINIMA_PX = 3
SACUDIDA_MAGNITUD_MAXIMA_PX = 8
"""Rango de la sacudida en énfasis (``PLAN.md``: "desplazamiento chico de 4-6
cuadros"). La duración sale de :data:`SACUDIDA_CUADROS_MINIMO`/``MAXIMO`` y la
magnitud (en píxeles, antes de escalar por :data:`SUPERSAMPLE`) de
:data:`SACUDIDA_MAGNITUD_MINIMA_PX`/``MAXIMA``, ambas elegidas con
``random.Random(semilla)`` (ver :class:`AjustesDeMovimiento` y
:func:`_parametros_de_sacudida`) para que el mismo proyecto dé siempre la
misma sacudida."""


@dataclass(frozen=True)
class AjustesDeMovimiento:
    """Parámetros concretos de movimiento para una toma (change ``doodle-movimiento``).

    El default de cada campo reproduce el comportamiento de "zoom suave" que
    ya existía antes de este change: :func:`renderizar_toma` sin
    ``ajustes_de_movimiento`` (o con uno construido sin argumentos) da
    exactamente el mismo filtergraph que antes. :mod:`kota.estilos.interprete`
    es quien arma este objeto a partir de un
    :class:`~kota.estilos.preset.Preset`.

    Atributos:
        modo: :data:`MODO_ZOOM_SUAVE` o :data:`MODO_POP_Y_ZOOM`. Selecciona
            qué filtro arma :func:`renderizar_toma`; los tres flags de abajo
            solo tienen efecto con ``MODO_POP_Y_ZOOM``.
        zoom_incremento_por_cuadro, zoom_maximo: Igual que las constantes de
            módulo del mismo nombre (:data:`ZOOM_INCREMENTO_POR_CUADRO`,
            :data:`ZOOM_MAXIMO`), pero por-instancia para que un preset pueda
            pedir un ritmo de zoom distinto.
        pop_activado: Entrada "pop" con rebote en los primeros
            :data:`POP_CUADROS` cuadros de la toma.
        cadencia_a_dos: El zoom avanza cada 2 cuadros ("on twos") en vez de
            cada uno.
        sacudida_en_enfasis: Sacudida chica en las tomas con
            :attr:`~kota.core.plan_de_render.PlanDeToma.es_de_enfasis`.
    """

    modo: str = MODO_ZOOM_SUAVE
    zoom_incremento_por_cuadro: float = ZOOM_INCREMENTO_POR_CUADRO
    zoom_maximo: float = ZOOM_MAXIMO
    pop_activado: bool = False
    cadencia_a_dos: bool = False
    sacudida_en_enfasis: bool = False


@dataclass(frozen=True)
class AjustesDeSubtitulos:
    """Parámetros de estilo de los subtítulos quemados (change ``doodle-textura-y-subtitulos``).

    El default de cada campo reproduce exactamente el ``.ass`` de siempre
    (:data:`~kota.core.subtitulos_ass.FUENTE_POR_DEFECTO`, sin resaltar
    ninguna palabra, sin ``fontsdir`` extra): :func:`renderizar_toma` sin
    ``ajustes_de_subtitulos`` (o con uno construido sin argumentos) da el
    mismo archivo ``.ass`` y el mismo filtro ``ass=`` que antes de este
    change. :mod:`kota.estilos.interprete` arma este objeto a partir de un
    :class:`~kota.estilos.preset.Preset`.

    Atributos:
        fuente: ``Fontname:`` del estilo ``.ass`` (ver
            :func:`~kota.core.subtitulos_ass.generar_ass`).
        color_de_palabra_clave: Tag de color ASS (``&HBBGGRR&``) para la
            palabra clave de cada grupo, o ``None`` para no resaltar nada —
            ver :data:`~kota.core.subtitulos_ass.COLOR_ASS_ROJO`.
        carpeta_de_fuentes: Carpeta a pasarle como ``fontsdir=`` al filtro
            ``ass=`` (ver el gotcha real documentado en
            :mod:`kota.core.subtitulos_ass`: sin esto, una fuente
            vendorizada que no está instalada en el sistema cae en silencio
            a un fallback sans-serif). ``None`` no agrega la opción —
            correcto para :attr:`fuente` igual a
            :data:`~kota.core.subtitulos_ass.FUENTE_POR_DEFECTO`, que
            ``libass`` ya resuelve contra las fuentes del sistema.
    """

    fuente: str = FUENTE_POR_DEFECTO
    color_de_palabra_clave: str | None = None
    carpeta_de_fuentes: Path | None = None


NOISE_ALLS_POR_DEFECTO = 8
"""Fuerza del filtro ``noise`` (``alls=``, 0-100) de la textura de "papel"
(ver :class:`AjustesDeTextura`). 8 es sutil a propósito: ``PLAN.md`` pide
"intensidad razonable (no exagerada), que siga siendo legible" — un grano
visible pero que no compita con el contraste del subtítulo quemado encima."""

_FILTRO_TEXTURA = "noise=alls={intensidad}:allf=t+u,vignette=PI/5"
"""Aproximación barata a "textura de papel + viñeta" con filtros estándar de
FFmpeg, sin ningún archivo de imagen de por medio (ver la decisión en el
docstring del módulo, "Textura de papel..."). ``allf=t+u`` (temporal +
uniforme) hace que el grano cambie cuadro a cuadro, más parecido a grano de
película/papel que un patrón de ruido estático repetido. ``vignette=PI/5``
es el ángulo por defecto que documenta el propio filtro de FFmpeg — un
oscurecimiento suave en las esquinas, no dramático."""


@dataclass(frozen=True)
class AjustesDeTextura:
    """Textura de "papel" + viñeta sobre el video (change ``doodle-textura-y-subtitulos``).

    Decisión — **decisión mía, a revisar**: no hay ningún archivo de imagen
    de textura real (eso sería otro asset a conseguir, fuera del alcance de
    este change); en su lugar, ``noise`` + ``vignette`` (dos filtros
    estándar de FFmpeg, verificados presentes en el binario que empaqueta
    Kota — ``ffmpeg -filters``) aproximan el efecto sin depender de un
    archivo. Cambiar esto por una textura de imagen real más adelante no
    cambiaría la interfaz de :class:`AjustesDeTextura` (seguiría siendo
    ``activada``/``intensidad``), solo :func:`_filtro_textura`.

    ``activada=False`` (el default) no agrega ningún filtro: mismo
    filtergraph que antes de este change.
    """

    activada: bool = False
    intensidad_de_ruido: int = NOISE_ALLS_POR_DEFECTO


def _filtro_textura(ajustes: AjustesDeTextura) -> str | None:
    """El filtro ``noise,vignette`` de :data:`_FILTRO_TEXTURA`, o ``None`` si no está activada."""
    if not ajustes.activada:
        return None
    return _FILTRO_TEXTURA.format(intensidad=ajustes.intensidad_de_ruido)


VOLUMEN_SFX_POP_POR_DEFECTO = 0.6
"""Ganancia lineal del SFX de "pop" (change ``doodle-sonidos``) al mezclarse
sobre la narración/música. Sutil a propósito —pedido explícito del change:
"no debe tapar la narración"—, del mismo orden que
:data:`VOLUMEN_MUSICA_POR_DEFECTO` (0.25) pero un poco más alto porque el pop
sí compite directamente en el tiempo con la voz (arranca junto con el
cuadro 0 de la toma, que es también donde suele empezar la frase) y encima
es un evento cortísimo (~180ms), mientras que la música ya cede con
``sidechaincompress`` y suena todo el video.

Subido de 0.18 a 0.6 (bug real, no solo ajuste de gusto): con 0.18 y el
envolvente original de :func:`~kota.core.sonidos.generar_pop` (ver su
docstring), el pop no tenía efecto medible — el RMS combinado era
indistinguible del de la narración sola (~0.07% de diferencia, ruido de
medición). Con el envolvente corregido, 0.18 seguía dando solo ~1% —
audible en los hechos pero un margen de test demasiado ajustado para ser
confiable. 0.6 da una diferencia de ~3-5% de RMS en la ventana del pop
contra una narración *ya sonando fuerte* en esa misma ventana (el caso más
desfavorable: en la práctica el pop rara vez coincide con el pico exacto de
la voz), sin clipear (pico verificado bien por debajo de la escala completa,
ver el docstring de :func:`~kota.core.sonidos.generar_pop`). Sigue siendo
"sutil" en el sentido de no tapar la narración — el objetivo nunca fue que
domine, solo que sea real."""


@dataclass(frozen=True)
class AjustesDeSonido:
    """SFX sintetizados mezclados en el render (change ``doodle-sonidos``).

    Placeholder honesto (ver :mod:`kota.core.sonidos`): el WAV que se mezcla
    no es una grabación, es síntesis de FFmpeg puro. Cambiar eso más adelante
    no toca esta clase ni a :func:`renderizar`/:func:`mezclar_audio` — solo
    lo que hay detrás de :func:`~kota.core.sonidos.obtener_pop_cacheado`.

    Atributos:
        pop_activado: Si es ``True``, :func:`renderizar` mezcla el SFX de
            "pop" (:func:`~kota.core.sonidos.generar_pop`) al inicio de cada
            :class:`~kota.core.plan_de_render.PlanDeToma` que tiene imagen
            (``imagen is not None``) — el mismo criterio con el que
            :func:`renderizar_toma` decide si aplica el efecto visual "pop y
            zoom" (:data:`MODO_POP_Y_ZOOM`). Deliberadamente **no** depende
            de si ``ajustes_de_movimiento.pop_activado`` también está en
            ``True``: son dos preguntas distintas (¿se ve el pop? ¿se
            escucha el pop?) que un preset puede querer separar, aunque los
            dos presets del catálogo de hoy activan ambos juntos.
        volumen_pop: Ganancia lineal del SFX (ver
            :data:`VOLUMEN_SFX_POP_POR_DEFECTO`).
    """

    pop_activado: bool = False
    volumen_pop: float = VOLUMEN_SFX_POP_POR_DEFECTO


COLOR_DE_RELLENO = "black"
"""Fondo que se renderiza cuando una toma no tiene imagen
(:attr:`~kota.core.plan_de_render.PlanDeToma.imagen` es ``None``). Elegir un
color/placa de estilo es decisión del preset (``estilos-como-presets``,
Fase 3); acá el mínimo indispensable es no romper el render por una imagen
faltante, que es el escenario normal documentado en
:mod:`kota.core.plan_de_render`."""

PRESET_LIBX264 = "faster"
CRF_LIBX264 = 20
"""Codificación H.264 por CPU. ``faster`` (no ``medium``, el default de
libx264) porque este change todavía no paraleliza tomas entre sí
(``medir-y-paralelizar`` lo hace): sin eso, un preset más lento multiplica
directamente el tiempo total de render por escena. ``crf=20`` es
visualmente casi sin pérdida para contenido con poco detalle de alta
frecuencia (doodle, imágenes planas) y dista del extremo "sin pérdida"
(``crf=0``, archivos enormes) que nadie pidió."""

TIMEOUT_POR_TOMA = 60.0
"""Timeout de :func:`~kota.core.ffmpeg.ejecutar_ffmpeg` para el render de
*una sola toma* (:func:`renderizar_toma`) — más corto que
:data:`~kota.core.ffmpeg.TIMEOUT_POR_DEFECTO` (600s) a propósito.

Ya no es lo único que acota cuánto espera alguien que cancela mientras una
toma está colgada (change ``cancelacion-real-mata-proceso``):
:func:`renderizar_toma` le pasa el ``cancelar`` de :func:`renderizar` a
``ejecutar_ffmpeg``, que mata el proceso en curso apenas lo ve activado
(polling corto, ver el docstring de ese módulo) — cancelar corta en el
orden de décimas de segundo, no de :data:`TIMEOUT_POR_TOMA`. Este timeout
sigue siendo la red de seguridad para el caso en que **nadie** canceló pero
la toma igual se cuelga sola (imagen corrupta, filtro en loop): una toma es
un clip de segundos (una escena entera, no el video completo) codificado
con ``libx264 -preset faster`` — 60s es generoso incluso a resolución
completa en una máquina modesta; si algo tarda más que eso, algo ya está
mal y cortar ahí es lo correcto, no una toma lenta pero sana que se corte
de casualidad.

Los demás usos de :func:`~kota.core.ffmpeg.ejecutar_ffmpeg` en este módulo
(:func:`unir_tomas`, :func:`mezclar_audio`) siguen con el timeout por
defecto: no están en el camino de cancelación entre tomas (corren una sola
vez, al final) y :func:`mezclar_audio` procesa la narración completa del
video (podría ser un archivo largo en un video de 15-20 min), así que
necesitan más margen."""

LUFS_OBJETIVO = "-16.0"
"""Loudness objetivo de :data:`PLAN.md` (sección "Veredictos de stack"):
-16 LUFS es el nivel percibido como "normal" en YouTube; sin normalizar, los
videos de Kota suenan más bajos que el resto de la plataforma."""

VOLUMEN_MUSICA_POR_DEFECTO = 0.25
"""Ganancia lineal de la música **antes** del ducking. Un valor bajo porque
``sidechaincompress`` reduce más la música mientras hay voz, pero el nivel de
base (silencios, pausas entre escenas) tiene que quedar de fondo, no compitiendo
con la narración."""

RUIDO_DE_PISO_AMPLITUD = 0.0005
"""Gotcha real de FFmpeg, encontrado armando este change: ``loudnorm`` calcula
la ganancia a partir del loudness medido de *todo* el archivo, y una narración
de **silencio digital puro** (todos los sample en 0 — exactamente lo que
escribe el proveedor de voz falso que usan los tests, y lo que puede pasar en
producción con un bloque de audio realmente mudo) mide ``-inf`` LUFS.
Con eso, tanto el modo por defecto (``linear=true``) como ``linear=false``
calculan una ganancia ``NaN`` que el encoder AAC rechaza (``Error submitting
audio frame to the encoder``, verificado a mano con el FFmpeg de
``imageio-ffmpeg`` 7.1). La salida no es evitar ``loudnorm`` en ese caso —
detectar "es silencio puro" de antemano requiere decodificar el audio antes de
armar el filtergraph, justo el trabajo que ``ejecutar_ffmpeg`` no hace — sino
mezclar un piso de ruido blanco **inaudible** (a esta amplitud, ~-66 dBFS)
antes de medir: eso alcanza para que el loudness medido deje de ser ``-inf``
sin afectar de forma perceptible una narración real."""

_UNION_SIN_TOMAS = "union_sin_tomas"
_NARRACION_REQUERIDA = "narracion_requerida"
# RENDER_CANCELADO vive en `kota.core.ffmpeg` (importado arriba) y se reexpone
# acá con el mismo nombre por compatibilidad: es el mismo `codigo` tanto si la
# cancelación se detecta *entre* tomas (este módulo, más abajo) como si se
# detecta *durante* una toma (`ejecutar_ffmpeg`, matando el proceso en curso;
# ver el docstring de `renderizar`, parámetro `cancelar`).


def _ruta_para_filtro(ruta: Path) -> str:
    """Escapa una ruta para usarla como valor de opción dentro de un filtergraph.

    Ver "Rutas con espacios/paréntesis..." en el docstring del módulo.
    """
    escapada = str(ruta).replace("\\", "/").replace(":", "\\:")
    return f"'{escapada}'"


def _ruta_para_lista_concat(ruta: Path) -> str:
    """Escapa una ruta para una línea ``file '...'`` del demuxer ``concat``.

    El demuxer ``concat`` de FFmpeg documenta que ``'`` y ``\\`` deben
    escaparse con ``\\`` dentro de las comillas simples; a diferencia de
    :func:`_ruta_para_filtro`, acá **no** se toca ``:`` ni se convierten los
    separadores, porque este formato no es un filtergraph.
    """
    return str(ruta).replace("\\", "\\\\").replace("'", "\\'")


def _filtro_zoom_suave(
    ancho: int,
    alto: int,
    fps: int,
    *,
    zoom_de_entrada: float = 1.0,
    direccion: int = 1,
    incremento: float = ZOOM_INCREMENTO_POR_CUADRO,
    maximo: float = ZOOM_MAXIMO,
) -> str:
    """Filtergraph de video del modo "zoom suave": supersample, crop centrado, zoompan.

    ``incremento``/``maximo`` son parámetros (y no las constantes de módulo a
    secas) desde ``doodle-movimiento``, para que un preset con
    ``modo="zoom_suave"`` pueda pedir un ritmo de zoom distinto sin cambiar de
    modo.

    ``zoom_de_entrada``/``direccion`` (change ``zoom-alternado-y-continuo``,
    pedido real del usuario: "siempre se hace zoom hacia adelante" y "en la
    transición de escenas hay un zoom de golpe"): la expresión de zoom pasó
    de **recursiva** (``z='min(zoom+incremento,maximo)'``, que siempre
    arranca en 1.0 porque no tiene forma de heredar un valor de la toma
    anterior) a **absoluta**, en función de ``on`` (el número de cuadro
    dentro de esta toma) — la misma técnica que ya usa
    :func:`_construir_expresion_de_zoom` para :data:`MODO_POP_Y_ZOOM`. Con
    ``direccion=1`` acerca desde ``zoom_de_entrada`` hasta ``maximo``; con
    ``direccion=-1`` aleja desde ``zoom_de_entrada`` hasta ``1.0``. Quien
    decide ``zoom_de_entrada`` de cada toma es
    :func:`_zooms_de_entrada_por_toma`, encadenando el zoom de salida de una
    toma como entrada de la siguiente y alternando la dirección — así una
    escena se acerca y la siguiente se aleja (o viceversa), sin el salto de
    zoom que había al reiniciar siempre en 1.0. Los defaults reproducen el
    comportamiento de antes (arrancar en 1.0, acercando).
    """
    ancho_2x, alto_2x = ancho * SUPERSAMPLE, alto * SUPERSAMPLE
    if direccion >= 0:
        zoom_expr = f"min({zoom_de_entrada}+{incremento}*on,{maximo})"
    else:
        zoom_expr = f"max({zoom_de_entrada}-{incremento}*on,1.0)"
    return (
        f"scale={ancho_2x}:{alto_2x}:force_original_aspect_ratio=increase,"
        f"crop={ancho_2x}:{alto_2x},"
        f"zoompan=z='{zoom_expr}':"
        "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"d=1:s={ancho}x{alto}:fps={fps}"
    )


def _zooms_de_entrada_por_toma(
    tomas: Sequence[PlanDeToma], incremento: float, maximo: float
) -> list[tuple[float, int]]:
    """Por toma, con qué zoom arranca y en qué dirección el modo "zoom suave".

    Alterna la dirección (acercando, alejando, acercando, ...) y encadena el
    zoom de salida de una toma como el zoom de entrada de la siguiente —nunca
    un reset a 1.0—, así el corte entre dos tomas no tiene ningún salto de
    zoom: el nivel es continuo, solo cambia de dirección (ver el docstring de
    :func:`_filtro_zoom_suave`).

    Las tomas sin imagen o con un clip de video (ninguna de las dos usa este
    filtro, ver :func:`renderizar_toma`) no consumen ni interrumpen la
    cadena: se les asigna el estado actual sin avanzarlo, para que la
    siguiente toma que sí haga zoom continúe exactamente donde la última lo
    dejó.
    """
    resultado: list[tuple[float, int]] = []
    zoom_actual = 1.0
    direccion_actual = 1
    for toma in tomas:
        resultado.append((zoom_actual, direccion_actual))
        if toma.imagen is None or es_video(toma.imagen.name):
            continue
        if direccion_actual >= 0:
            zoom_actual = min(zoom_actual + incremento * toma.cuadros, maximo)
        else:
            zoom_actual = max(zoom_actual - incremento * toma.cuadros, 1.0)
        direccion_actual *= -1
    return resultado


def _construir_expresion_de_zoom(ajustes: AjustesDeMovimiento) -> str:
    """La expresión ``z=`` de ``zoompan`` para :data:`MODO_POP_Y_ZOOM`.

    A diferencia de :func:`_filtro_zoom_suave` (recursiva: cada cuadro lee el
    ``zoom`` del cuadro anterior), esta expresión es **absoluta**: calcula el
    zoom del cuadro ``on`` directamente en función de ``on``, sin depender del
    valor anterior. Eso es lo que permite componer el pop (que necesita fijar
    un valor concreto en los primeros cuadros, no "seguir incrementando desde
    donde estaba") con la cadencia a dos sin dos ramas de código separadas.

    Cadencia a dos (``PLAN.md``): en vez de que el zoom avance con ``on``,
    avanza con ``floor(on/2)`` — el mismo valor dos cuadros seguidos antes de
    saltar al siguiente, la técnica de animación "on twos".

    Pop (``PLAN.md``): si :attr:`AjustesDeMovimiento.pop_activado`, los
    primeros :data:`POP_CUADROS` cuadros usan una curva a trozos
    (:data:`POP_ZOOM_INICIAL` → :data:`POP_ZOOM_PICO` → ``1.0``) en vez de la
    fórmula base; de ahí en más, la fórmula base retoma desde ``1.0`` (que es
    justo donde el pop la deja).
    """
    paso = "floor(on/2)" if ajustes.cadencia_a_dos else "on"
    base = f"min(1+{ajustes.zoom_incremento_por_cuadro}*{paso},{ajustes.zoom_maximo})"
    if not ajustes.pop_activado:
        return base

    subida_al_pico = POP_ZOOM_PICO - POP_ZOOM_INICIAL
    bajada_al_reposo = POP_ZOOM_PICO - 1.0
    cuadros_de_bajada = POP_CUADROS - POP_CUADRO_PICO
    subida = f"({POP_ZOOM_INICIAL}+{subida_al_pico}*on/{POP_CUADRO_PICO})"
    bajada = f"({POP_ZOOM_PICO}-{bajada_al_reposo}*(on-{POP_CUADRO_PICO})/{cuadros_de_bajada})"
    return f"if(lt(on,{POP_CUADRO_PICO}),{subida},if(lt(on,{POP_CUADROS}),{bajada},{base}))"


def _parametros_de_sacudida(rng: random.Random) -> tuple[int, int, int]:
    """``(duracion_en_cuadros, dx_px, dy_px)`` de una sacudida, desde ``rng``.

    ``dx``/``dy`` son desplazamientos con signo (pueden ser negativos): la
    dirección de la sacudida también es parte de lo aleatorio, no solo la
    magnitud. En píxeles del espacio *antes* de aplicar
    :data:`SUPERSAMPLE` — :func:`_filtro_pop_y_zoom` los escala.
    """
    duracion = rng.randint(SACUDIDA_CUADROS_MINIMO, SACUDIDA_CUADROS_MAXIMO)
    dx = rng.choice((-1, 1)) * rng.randint(SACUDIDA_MAGNITUD_MINIMA_PX, SACUDIDA_MAGNITUD_MAXIMA_PX)
    dy = rng.choice((-1, 1)) * rng.randint(SACUDIDA_MAGNITUD_MINIMA_PX, SACUDIDA_MAGNITUD_MAXIMA_PX)
    return duracion, dx, dy


def _filtro_pop_y_zoom(
    ancho: int,
    alto: int,
    fps: int,
    ajustes: AjustesDeMovimiento,
    *,
    es_de_enfasis: bool,
    rng: random.Random,
) -> str:
    """Filtergraph de video del modo "pop y zoom": zoom suave + pop + cadencia + sacudida.

    Misma base de ``scale``/``crop``/``zoompan`` que :func:`_filtro_zoom_suave`
    (ver el docstring del módulo, "Rutas con espacios/paréntesis..." no aplica
    acá, pero sí el mismo criterio de un solo filtergraph por toma). El zoom
    sale de :func:`_construir_expresion_de_zoom`; la sacudida, si
    ``ajustes.sacudida_en_enfasis`` y ``es_de_enfasis`` son ambos verdaderos,
    se suma a ``x``/``y`` solo durante su ventana de cuadros
    (:func:`_parametros_de_sacudida`), arrancando apenas termina el pop (o en
    el cuadro 0 si no hay pop) para no competir visualmente con él.
    """
    ancho_2x, alto_2x = ancho * SUPERSAMPLE, alto * SUPERSAMPLE
    zoom_expr = _construir_expresion_de_zoom(ajustes)
    x_expr = "iw/2-(iw/zoom/2)"
    y_expr = "ih/2-(ih/zoom/2)"

    if ajustes.sacudida_en_enfasis and es_de_enfasis:
        inicio = POP_CUADROS if ajustes.pop_activado else 0
        duracion, dx, dy = _parametros_de_sacudida(rng)
        condicion = f"between(on,{inicio},{inicio + duracion})"
        x_expr += f"+if({condicion},{dx * SUPERSAMPLE},0)"
        y_expr += f"+if({condicion},{dy * SUPERSAMPLE},0)"

    return (
        f"scale={ancho_2x}:{alto_2x}:force_original_aspect_ratio=increase,"
        f"crop={ancho_2x}:{alto_2x},"
        f"zoompan=z='{zoom_expr}':x='{x_expr}':y='{y_expr}':"
        f"d=1:s={ancho}x{alto}:fps={fps}"
    )


def _filtro_video_sin_zoom(ancho: int, alto: int, fps: int, duracion: float) -> str:
    """Filtergraph de un clip de video (change ``mezclar-video-e-imagenes``): sin zoom/paneo.

    Mismo encuadre que las imágenes (``scale`` a cubrir + ``crop`` centrado a
    ``ancho``x``alto``) pero sin ``zoompan``: el clip ya trae su propio
    movimiento filmado, sumarle una animación de cámara encima se decidió que
    se vería como "doble movimiento" (decisión con el usuario). Sin
    supersampling tampoco: existe en el camino de imagen específicamente para
    suavizar el ``zoompan`` (ver el docstring del módulo), y acá no hay
    ``zoompan`` que suavizar.

    ``tpad=stop_mode=clone:stop_duration=<duracion>`` clona el último cuadro
    decodificado y lo sostiene por ``duracion`` segundos más, sin importar
    cuánto dure el clip de origen — de sobra para cubrir el caso "el video es
    más corto que lo que necesita la escena" (decisión con el usuario:
    congelar el último cuadro, no estirar el video). ``trim=duration=`` corta
    lo que sobre, cubriendo el caso contrario ("el video es más largo"). Que
    el resultado no sea exacto al cuadro no importa: el llamador (
    :func:`renderizar_toma`) igual corta con ``-frames:v`` al final —el mismo
    mecanismo que ya usa el camino de imagen (ver el docstring del módulo,
    "``-framerate`` en la imagen de entrada")—, así que acá alcanza con
    producir *al menos* los cuadros que hagan falta.
    """
    return (
        f"scale={ancho}:{alto}:force_original_aspect_ratio=increase,"
        f"crop={ancho}:{alto},"
        f"fps={fps},"
        f"tpad=stop_mode=clone:stop_duration={duracion:.6f},"
        f"trim=duration={duracion:.6f},"
        "setpts=PTS-STARTPTS"
    )


def _argumentos_de_salida_comunes(
    cuadros: int, fps: int, hilos_de_encoder: int | None
) -> list[str]:
    """La cola de argumentos de FFmpeg que comparten todas las tomas: cuántos
    cuadros exactos, el códec y la calidad."""
    argumentos = [
        "-frames:v",
        str(cuadros),
        "-r",
        str(fps),
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        PRESET_LIBX264,
        "-crf",
        str(CRF_LIBX264),
        "-pix_fmt",
        "yuv420p",
    ]
    if hilos_de_encoder is not None:
        argumentos += ["-threads", str(hilos_de_encoder)]
    return argumentos


def renderizar_toma(
    plan_toma: PlanDeToma,
    ancho: int,
    alto: int,
    fps: int,
    ass_path: Path | None,
    destino: Path,
    *,
    hilos_de_encoder: int | None = None,
    ajustes_de_movimiento: AjustesDeMovimiento | None = None,
    ajustes_de_subtitulos: AjustesDeSubtitulos | None = None,
    ajustes_de_textura: AjustesDeTextura | None = None,
    semilla: int = 0,
    cancelar: threading.Event | None = None,
    zoom_de_entrada: float = 1.0,
    direccion_de_zoom: int = 1,
) -> None:
    """Renderiza una toma: imagen (o fondo liso) + movimiento + textura + subtítulos quemados.

    No dibuja transiciones: :attr:`PlanDeToma.imagen_anterior` está en el
    plan para que ``doodle-transiciones`` (Fase 3) lo use más adelante, pero
    este change no lo lee. Cada toma es autocontenida.

    Args:
        plan_toma: La toma a renderizar. Si ``imagen`` es ``None`` se
            renderiza un fondo :data:`COLOR_DE_RELLENO` liso (con un aviso
            en el log), sin zoom.
        ancho, alto: Resolución de salida en píxeles.
        fps: Cuadros por segundo de salida (debe coincidir con el ``fps`` con
            el que se calcularon los cuadros del plan).
        ass_path: Subtítulos a quemar (ya recortados y desplazados al tiempo
            de esta toma, ver :func:`_ass_de_la_toma`), o ``None`` si la toma
            no tiene subtítulos.
        destino: Ruta del ``.mp4`` de la toma.
        hilos_de_encoder: ``-threads`` de FFmpeg para *este* proceso. ``None``
            deja que FFmpeg decida (todos los núcleos); acotarlo evita que
            ``libx264`` sobresuscriba la CPU cuando :func:`renderizar` corre
            varias tomas en paralelo (ver docstring del módulo).
        ajustes_de_movimiento: Modo de movimiento y sus parámetros (change
            ``doodle-movimiento``). ``None`` (el default) reproduce el
            "zoom suave" de siempre —:class:`AjustesDeMovimiento` por su
            cuenta ya tiene ese default, así que un llamador que no pasa este
            argumento nunca nota el change.
        ajustes_de_subtitulos: Solo afecta el filtro ``ass=`` (agrega
            ``fontsdir=`` si :attr:`AjustesDeSubtitulos.carpeta_de_fuentes`
            no es ``None``, ver el gotcha en
            :mod:`kota.core.subtitulos_ass`). El *contenido* del ``.ass``
            —fuente y color de la palabra clave— ya viene decidido en
            ``ass_path``, que arma :func:`_ass_de_la_toma` antes de llamar
            acá. ``None`` (el default) no agrega ``fontsdir``.
        ajustes_de_textura: Textura de "papel" + viñeta (change
            ``doodle-textura-y-subtitulos``). ``None`` (el default) no agrega
            ningún filtro.
        semilla: Semilla para la sacudida de énfasis
            (:attr:`AjustesDeMovimiento.sacudida_en_enfasis`), normalmente
            :attr:`~kota.core.plan_de_render.PlanDeRender.semilla`. Se combina
            con :attr:`~kota.core.plan_de_render.PlanDeToma.numero_de_escena`
            (``random.Random(semilla + numero_de_escena)``) para que cada
            toma tenga su propia secuencia de azar, determinística por
            proyecto. Sin efecto si el modo no es :data:`MODO_POP_Y_ZOOM` o
            la toma no tiene sacudida activada.
        cancelar: Se pasa tal cual a
            :func:`~kota.core.ffmpeg.ejecutar_ffmpeg` (change
            ``cancelacion-real-mata-proceso``): si se activa mientras el
            proceso de FFmpeg de *esta* toma está corriendo, lo mata. ``None``
            (el default) es "sin cancelación", igual que antes de este
            change.
        zoom_de_entrada, direccion_de_zoom: Solo con :data:`MODO_ZOOM_SUAVE`
            (change ``zoom-alternado-y-continuo``) — ver
            :func:`_filtro_zoom_suave` y :func:`_zooms_de_entrada_por_toma`,
            que es quien las calcula para cada toma de un
            :class:`~kota.core.plan_de_render.PlanDeRender`. Los defaults
            (``1.0``, ``1``) reproducen el "siempre arranca en 1.0 acercando"
            de antes de este change.

    Levanta:
        ErrorDeSistema: lo que levante :func:`~kota.core.ffmpeg.ejecutar_ffmpeg`.
        ErrorDeUsuario: con ``codigo=`` :data:`RENDER_CANCELADO` si
            ``cancelar`` se activó mientras se renderizaba esta toma.
    """
    duracion = plan_toma.cuadros / fps
    ajustes = ajustes_de_movimiento or AjustesDeMovimiento()

    if plan_toma.imagen is not None and es_video(plan_toma.imagen.name):
        # Change `mezclar-video-e-imagenes`: un clip de video ya tiene su
        # propio movimiento filmado, así que no se le suma zoom/paneo (D en
        # la decisión con el usuario) — se lee tal cual, sin `-loop` (no es
        # una imagen fija) y sin su audio (`-an` ya está en la cola común de
        # argumentos, más abajo: la narración de Kota es la única pista). El
        # `-t` de entrada acota cuánto lee FFmpeg del archivo (protege contra
        # un video mucho más largo de lo que hace falta, subido por error) —
        # con margen sobre `duracion`, nunca tan justo como para dejar a
        # `tpad` sin material si el clip mide justo lo esperado.
        entrada = ["-i", str(plan_toma.imagen), "-t", f"{duracion + 2.0:.6f}"]
        filtros = [_filtro_video_sin_zoom(ancho, alto, fps, duracion)]
    elif plan_toma.imagen is not None:
        entrada = [
            "-loop",
            "1",
            "-framerate",
            str(fps),
            "-t",
            f"{duracion:.6f}",
            "-i",
            str(plan_toma.imagen),
        ]
        if ajustes.modo == MODO_POP_Y_ZOOM:
            rng = random.Random(semilla + plan_toma.numero_de_escena)
            filtro_de_movimiento = _filtro_pop_y_zoom(
                ancho,
                alto,
                fps,
                ajustes,
                es_de_enfasis=plan_toma.es_de_enfasis,
                rng=rng,
            )
        else:
            filtro_de_movimiento = _filtro_zoom_suave(
                ancho,
                alto,
                fps,
                zoom_de_entrada=zoom_de_entrada,
                direccion=direccion_de_zoom,
                incremento=ajustes.zoom_incremento_por_cuadro,
                maximo=ajustes.zoom_maximo,
            )
        filtros = [filtro_de_movimiento]
    else:
        logger.warning(
            "La toma de la escena %s no tiene imagen: se renderiza un fondo liso (%s).",
            plan_toma.numero_de_escena,
            COLOR_DE_RELLENO,
        )
        entrada = [
            "-f",
            "lavfi",
            "-t",
            f"{duracion:.6f}",
            "-i",
            f"color=c={COLOR_DE_RELLENO}:s={ancho}x{alto}:r={fps}",
        ]
        filtros = []

    filtro_de_textura = _filtro_textura(ajustes_de_textura or AjustesDeTextura())
    if filtro_de_textura is not None:
        filtros.append(filtro_de_textura)

    if ass_path is not None:
        filtro_ass = f"ass={_ruta_para_filtro(ass_path)}"
        carpeta_de_fuentes = (
            ajustes_de_subtitulos.carpeta_de_fuentes if ajustes_de_subtitulos else None
        )
        if carpeta_de_fuentes is not None:
            filtro_ass += f":fontsdir={_ruta_para_filtro(carpeta_de_fuentes)}"
        filtros.append(filtro_ass)

    argumentos = [*entrada]
    if filtros:
        argumentos += ["-vf", ",".join(filtros)]
    argumentos += _argumentos_de_salida_comunes(plan_toma.cuadros, fps, hilos_de_encoder)
    argumentos.append(str(destino))
    ejecutar_ffmpeg(argumentos, timeout=TIMEOUT_POR_TOMA, cancelar=cancelar)


def unir_tomas(rutas_de_tomas: list[Path], destino: Path) -> None:
    """Une los clips de cada toma sin recomprimir (demuxer ``concat``, ``-c copy``).

    Rápido y con memoria acotada porque FFmpeg no decodifica ni recodifica un
    solo cuadro: solo reempaqueta los flujos ya codificados. La condición es
    que todas las tomas compartan códec, resolución y ``fps`` — que es
    exactamente lo que garantiza que todas se generen con
    :func:`renderizar_toma` y los mismos parámetros.

    Levanta:
        ErrorDeSistema: con ``codigo="union_sin_tomas"`` si ``rutas_de_tomas``
            está vacío; lo que levante
            :func:`~kota.core.ffmpeg.ejecutar_ffmpeg` si FFmpeg falla.
    """
    if not rutas_de_tomas:
        raise ErrorDeSistema("No hay tomas para unir en un video.", codigo=_UNION_SIN_TOMAS)

    lista = destino.parent / f"{destino.stem}_lista.txt"
    contenido = "\n".join(f"file '{_ruta_para_lista_concat(ruta)}'" for ruta in rutas_de_tomas)
    lista.parent.mkdir(parents=True, exist_ok=True)
    lista.write_text(contenido, encoding="utf-8")
    try:
        ejecutar_ffmpeg(
            ["-f", "concat", "-safe", "0", "-i", str(lista), "-c", "copy", str(destino)]
        )
    finally:
        lista.unlink(missing_ok=True)


def _filtro_sfx(indice_entrada: int, tiempos: Sequence[float], volumen: float) -> str:
    """Filtro que coloca una copia de un SFX corto en cada instante de ``tiempos`` y las suma.

    ``asplit`` separa la entrada del SFX (un WAV cortito, la misma pista para
    todos los eventos) en tantas copias como eventos hay; cada copia se
    retrasa con ``adelay=<ms>:all=1`` (``all=1`` aplica el delay a todos los
    canales sin la sintaxis ``ms|ms|...`` por canal, que dependería de cuántos
    canales tenga el WAV —acá siempre 1, pero no hace falta apostar a eso) al
    tiempo exacto donde arranca esa toma; ``amix`` las suma todas en una sola
    pista y ``volume=`` aplica la ganancia final (sutil, ver
    :data:`VOLUMEN_SFX_POP_POR_DEFECTO`). Sale etiquetado ``[sfx_mix]``, listo
    para sumarse al ``amix`` final junto con ``[voz]``/``[musica_duck]``.

    ``normalize=0`` en el ``amix``: gotcha real, encontrado con la
    verificación por RMS de este change. Sin esto, ``amix`` (que por defecto
    escala cada entrada por ``1/cantidad_de_entradas`` para evitar clipping
    al *sumar* señales simultáneas) atenúa el pop en proporción a cuántos
    eventos hay en todo el video, aunque ninguno se superponga con otro —acá
    los pops nunca se solapan (una toma no puede empezar antes de que termine
    la anterior), así que no hace falta esa protección, y perderla mantiene
    el volumen de cada pop consistente sin importar cuántas tomas tenga el
    video.

    ``tiempos`` no puede ser vacío (:func:`mezclar_audio` no llama a esta
    función si no hay eventos).
    """
    cantidad = len(tiempos)
    ramas = [
        f"[{indice_entrada}:a]asplit={cantidad}" + "".join(f"[sfx{i}]" for i in range(cantidad))
    ]
    for indice, tiempo in enumerate(tiempos):
        milisegundos = max(0, round(tiempo * 1000))
        ramas.append(f"[sfx{indice}]adelay={milisegundos}:all=1[sfxd{indice}]")
    entradas_de_amix = "".join(f"[sfxd{i}]" for i in range(cantidad))
    ramas.append(
        f"{entradas_de_amix}amix=inputs={cantidad}:duration=longest:"
        f"dropout_transition=0:normalize=0,volume={volumen}[sfx_mix]"
    )
    return ";".join(ramas)


def mezclar_audio(
    video: Path,
    narracion: Path,
    musica: Path | None,
    volumen_musica: float,
    destino: Path,
    *,
    sfx: Path | None = None,
    tiempos_de_sfx: Sequence[float] = (),
    volumen_sfx: float = VOLUMEN_SFX_POP_POR_DEFECTO,
) -> None:
    """Mezcla narración (+ música opcional con ducking, + SFX opcional) sobre el video ya unido.

    La narración siempre pasa por ``loudnorm`` (:data:`LUFS_OBJETIVO`), y antes
    se le mezcla un piso de ruido inaudible (:data:`RUIDO_DE_PISO_AMPLITUD`,
    ver su docstring: es la forma de evitar un ``NaN`` real de ``loudnorm``
    con narraciones de silencio puro). Si hay música, además se le aplica
    ``volume`` (baja de base, :data:`VOLUMEN_MUSICA_POR_DEFECTO` por defecto)
    y ``sidechaincompress`` usando la voz como disparador: la música "cede"
    mientras hay narración (ducking) y vuelve a su nivel en los silencios. Sin
    música ni SFX, alcanza con normalizar la narración y copiarla como pista
    de audio del video —mismo filtergraph, byte a byte, que antes de que
    existiera ``sfx`` (change ``doodle-sonidos``): con ``sfx=None`` (el
    default) esta función es un no-op respecto de antes de ese change.

    SFX (change ``doodle-sonidos``, placeholder sintético —ver
    :mod:`kota.core.sonidos`): ``sfx`` es un WAV corto (hoy, siempre el mismo
    "pop") que se suma una vez por cada instante de ``tiempos_de_sfx`` (ver
    :func:`_filtro_sfx`), con ganancia ``volumen_sfx``. Es una pista más del
    ``amix`` final junto con la voz (y la música, si hay): no reemplaza nada,
    solo se suma.

    Bug real preexistente, encontrado y arreglado al construir la
    verificación por RMS de este change: el ``amix`` final (el que junta
    ``[voz]`` con ``[musica_duck]``/``[sfx_mix]`` cuando hay alguno de los
    dos) **no tenía** ``normalize=0``. El default de ``amix`` (``normalize=1``)
    reescala las entradas para evitar clipping al sumarlas — en la práctica,
    atenúa la voz ~6dB apenas se agrega una segunda pista, deshaciendo el
    ``loudnorm`` a :data:`LUFS_OBJETIVO` que ya se le había aplicado. Esto
    afectaba a **todo render con música** desde ``core-ejecutor-ffmpeg``
    (antes de que existiera SFX), no solo a los que agregó este change; no se
    había detectado porque no había ningún test que midiera el nivel de
    salida, solo que el pipeline no rompiera. El mismo razonamiento que ya
    tenía :func:`_filtro_sfx` (los pops no compiten por headroom entre sí)
    aplica acá: la voz, la música ya duckeada y el SFX ya están cada uno a su
    nivel final antes de este ``amix``; sumarlos no debería volver a
    atenuarlos.

    Args:
        video: El MP4 ya unido (video sin audio, ver :func:`unir_tomas`).
        narracion: WAV/MP3 con la narración completa del video, ya con la
            duración total del plan (la construye el llamador de
            :func:`renderizar` concatenando el audio por escena; este
            módulo no sabe de escenas).
        musica: Pista de música opcional, o ``None``.
        volumen_musica: Ganancia lineal de la música antes del ducking
            (ignorada si ``musica`` es ``None``).
        destino: Ruta del ``.mp4`` final.
        sfx: WAV corto a mezclar en cada instante de ``tiempos_de_sfx``, o
            ``None`` para no mezclar ningún SFX (el default).
        tiempos_de_sfx: Instantes (segundos desde el inicio del video) donde
            arranca una copia de ``sfx``. Ignorado si ``sfx`` es ``None``; si
            ``sfx`` no es ``None`` pero esta secuencia está vacía, tampoco se
            mezcla nada (no tiene sentido un ``amix`` de cero entradas).
        volumen_sfx: Ganancia lineal del SFX (ver
            :data:`VOLUMEN_SFX_POP_POR_DEFECTO`).

    Levanta:
        ErrorDeSistema: lo que levante :func:`~kota.core.ffmpeg.ejecutar_ffmpeg`.
    """
    ruido = f"anoisesrc=color=white:amplitude={RUIDO_DE_PISO_AMPLITUD}"

    def _filtro_voz_normalizada(etiqueta_salida: str) -> str:
        """Mezcla el piso de ruido con la narración y normaliza el resultado.

        ``[1:a]`` es la narración, ``[2:a]`` el piso de ruido de
        :data:`RUIDO_DE_PISO_AMPLITUD` (ver su docstring).
        """
        return (
            "[1:a][2:a]amix=inputs=2:duration=first:dropout_transition=0[pre_voz];"
            f"[pre_voz]loudnorm=I={LUFS_OBJETIVO}:TP=-1.5:LRA=11{etiqueta_salida}"
        )

    hay_musica = musica is not None
    hay_sfx = sfx is not None and len(tiempos_de_sfx) > 0

    entradas = ["-i", str(video), "-i", str(narracion), "-f", "lavfi", "-i", ruido]
    indice_siguiente = 3
    indice_musica: int | None = None
    if hay_musica:
        entradas += ["-i", str(musica)]
        indice_musica = indice_siguiente
        indice_siguiente += 1
    indice_sfx: int | None = None
    if hay_sfx:
        entradas += ["-i", str(sfx)]
        indice_sfx = indice_siguiente
        indice_siguiente += 1

    if not hay_musica and not hay_sfx:
        # Ni música ni SFX: exactamente el filtergraph de antes de `doodle-sonidos`.
        filtro_audio = _filtro_voz_normalizada("[audio]")
    else:
        partes = [_filtro_voz_normalizada("[voz]")]
        etiquetas = ["[voz]"]
        if hay_musica:
            partes.append(f"[{indice_musica}:a]volume={volumen_musica}[musica_baja]")
            partes.append(
                "[musica_baja][voz]sidechaincompress="
                "threshold=0.05:ratio=8:attack=5:release=300[musica_duck]"
            )
            etiquetas.append("[musica_duck]")
        if hay_sfx and indice_sfx is not None:
            partes.append(_filtro_sfx(indice_sfx, tiempos_de_sfx, volumen_sfx))
            etiquetas.append("[sfx_mix]")
        entradas_de_amix = "".join(etiquetas)
        partes.append(
            f"{entradas_de_amix}amix=inputs={len(etiquetas)}:"
            "duration=first:dropout_transition=200:normalize=0[audio]"
        )
        filtro_audio = ";".join(partes)

    argumentos = [
        *entradas,
        "-filter_complex",
        filtro_audio,
        "-map",
        "0:v",
        "-map",
        "[audio]",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-shortest",
        str(destino),
    ]
    ejecutar_ffmpeg(argumentos)


def _ass_de_la_toma(
    toma: PlanDeToma,
    subtitulos: Sequence[PlanDeSubtitulo],
    carpeta: Path,
    indice: int,
    *,
    ajustes_de_subtitulos: AjustesDeSubtitulos | None = None,
) -> Path | None:
    """Recorta y desplaza los subtítulos que caen en ``[toma.inicio, toma.fin)``.

    Ver "Un .ass por toma, no uno global" en el docstring del módulo.
    Devuelve ``None`` (sin escribir archivo) si ninguno cae en la ventana.

    ``ajustes_de_subtitulos`` decide ``fuente``/``color_de_palabra_clave`` del
    ``.ass`` (:attr:`PlanDeSubtitulo.indice_palabra_clave` viaja intacto desde
    el plan, así que la palabra resaltada es la misma sin importar en qué
    toma cae). ``None`` (el default) usa los defaults de
    :func:`~kota.core.subtitulos_ass.generar_ass` — el ``.ass`` de siempre.
    """
    de_la_toma = [
        PlanDeSubtitulo(
            texto=subtitulo.texto,
            inicio=subtitulo.inicio - toma.inicio,
            fin=subtitulo.fin - toma.inicio,
            indice_palabra_clave=subtitulo.indice_palabra_clave,
        )
        for subtitulo in subtitulos
        if toma.inicio <= subtitulo.inicio < toma.fin
    ]
    if not de_la_toma:
        return None
    ajustes = ajustes_de_subtitulos or AjustesDeSubtitulos()
    return generar_ass(
        de_la_toma,
        carpeta / f"toma_{indice:04d}.ass",
        fuente=ajustes.fuente,
        color_de_palabra_clave=ajustes.color_de_palabra_clave,
    )


def renderizar(
    plan: PlanDeRender,
    carpeta_de_trabajo: Path,
    destino: Path,
    *,
    narracion: Path,
    musica: Path | None = None,
    volumen_musica: float = VOLUMEN_MUSICA_POR_DEFECTO,
    ancho: int = ANCHO_16_9,
    alto: int = ALTO_16_9,
    max_workers: int | None = None,
    hilos_de_encoder: int | None = None,
    avisar_progreso: Callable[[int, int], None] | None = None,
    cancelar: threading.Event | None = None,
    ajustes_de_movimiento: AjustesDeMovimiento | None = None,
    ajustes_de_subtitulos: AjustesDeSubtitulos | None = None,
    ajustes_de_textura: AjustesDeTextura | None = None,
    ajustes_de_sonido: AjustesDeSonido | None = None,
    carpeta_de_sonidos: Path | None = None,
) -> Path:
    """Orquesta el render completo: una toma por escena, unión y mezcla de audio.

    Nota sobre la firma: ``PlanDeRender`` es deliberadamente puro (ver
    :mod:`kota.core.plan_de_render`) y no guarda rutas de audio, así que la
    narración final (la concatenación de los bloques de voz por escena, ya
    con la duración total del plan) y la música tienen que llegar como
    parámetros de esta función; no hay forma de derivarlas del plan solo.

    Las tomas se renderizan con ``max_workers`` procesos de FFmpeg en
    paralelo (ver el docstring del módulo: cada toma es un subproceso, así
    que un ``ThreadPoolExecutor`` alcanza). El orden de ``rutas_de_tomas``
    que ve :func:`unir_tomas` es siempre el de ``plan.tomas``, sin importar
    en qué orden terminan los workers — ``executor.map`` lo garantiza.

    Args:
        plan: El plan a ejecutar.
        carpeta_de_trabajo: Carpeta para los archivos intermedios (tomas
            individuales, ``.ass`` por toma, video unido sin audio). Se crea
            si no existe y **se borra siempre** al terminar, haya o no
            error (``try``/``finally``): un render fallido no debe dejar
            gigabytes de tomas sueltas.
        destino: Ruta del ``.mp4`` final.
        narracion: Audio de la narración completa (ver arriba).
        musica: Música opcional.
        volumen_musica: Ver :func:`mezclar_audio`.
        ancho, alto: Resolución de salida.
        max_workers: Tomas en paralelo. ``None`` o ``1`` = secuencial (el
            comportamiento original). No hay default "óptimo": se decide
            midiendo con ``scripts/medir_render.py`` en la máquina real.
        hilos_de_encoder: Se pasa tal cual a cada :func:`renderizar_toma`
            (``-threads`` de FFmpeg), para acotar la sobresuscripción
            cuando ``max_workers`` es alto.
        avisar_progreso: Si no es ``None``, se llama después de cada toma
            renderizada con ``(tomas_hechas, tomas_totales)``. Opcional y sin
            efecto en el render en sí: es el enganche que usa la capa HTTP
            (``kota.api.trabajos``) para actualizar el progreso que ve el
            usuario, sin que este módulo sepa nada de HTTP ni de trabajos.
        cancelar: Cancelación real (change ``cancelacion-real-mata-proceso``,
            sobre la base cooperativa de ``cancelacion-real``). Si no es
            ``None``, se chequea en dos niveles:

            1. **Entre tomas**: antes de arrancar cada toma que todavía no se
               lanzó, si ``cancelar.is_set()`` es verdadero se levanta
               :class:`~kota.core.errores.ErrorDeUsuario` con
               ``codigo=`` :data:`RENDER_CANCELADO` sin invocar FFmpeg para
               ella. Esto es lo único que hacía antes de este change.
            2. **Durante la toma en curso**: el mismo ``cancelar`` se pasa
               tal cual a cada :func:`renderizar_toma`, que se lo pasa a
               :func:`~kota.core.ffmpeg.ejecutar_ffmpeg` — ahí es donde de
               verdad se mata el proceso de FFmpeg (``terminate()``, con
               ``kill()`` de respaldo) apenas ``cancelar.is_set()`` es
               verdadero, sin esperar a que la toma termine sola ni a que
               venza :data:`TIMEOUT_POR_TOMA`.

            Decisión de diseño — reemplaza la versión anterior de este
            docstring, que documentaba "se eligió cancelar entre tomas y no
            matar el proceso en curso" como decisión deliberada (el
            argumento era que, con tomas de un par de segundos, esperar a
            que termine sola ya dejaba de consumir CPU en poco tiempo real,
            y que matar un ``Popen`` a mitad de camino era "una superficie
            nueva" que no hacía falta). Ese argumento no cubría el caso real
            que motivó este change: una toma que se **cuelga** (imagen
            corrupta, filtro en loop) seguía corriendo hasta
            :data:`TIMEOUT_POR_TOMA` (60s) después de apretar "Cancelar", y
            un usuario sin conocimientos técnicos que cancela y reintenta
            varias veces podía ver varios procesos de FFmpeg acumulados en
            el Administrador de tareas mientras tanto. La superficie nueva
            resultó chica y quedó **acotada a**
            :func:`~kota.core.ffmpeg.ejecutar_ffmpeg` — polling corto con
            ``Popen.communicate(timeout=...)`` + ``terminate()``→``kill()``,
            sin ``multiprocessing`` ni manejo de señales POSIX (en Windows,
            ``terminate()`` ya es ``TerminateProcess``, el mecanismo
            estándar y suficiente para matar ``ffmpeg.exe``): ni este
            módulo ni :mod:`kota.api.trabajos` necesitaron aprender qué es
            un ``Popen``. En modo paralelo (``max_workers>1``) las tomas que
            ``ThreadPoolExecutor.map`` ya empezó a ejecutar en un worker
            también se cancelan de la misma forma (cada una corre su propio
            ``ejecutar_ffmpeg`` con el mismo ``cancelar``); ninguna toma
            nueva arranca, igual que antes.
        ajustes_de_movimiento: Se pasa tal cual a cada :func:`renderizar_toma`,
            junto con ``plan.semilla`` (change ``doodle-movimiento``). ``None``
            (el default) da el "zoom suave" de siempre.
        ajustes_de_subtitulos: Se pasa a cada :func:`_ass_de_la_toma` (decide
            fuente/color del ``.ass``) y a cada :func:`renderizar_toma`
            (decide el ``fontsdir=`` del filtro). ``None`` (el default) da
            los subtítulos de siempre: fuente del sistema, sin resaltar.
        ajustes_de_textura: Se pasa tal cual a cada :func:`renderizar_toma`
            (change ``doodle-textura-y-subtitulos``). ``None`` (el default)
            no agrega textura.
        ajustes_de_sonido: SFX sintetizados a mezclar (change
            ``doodle-sonidos``, ver :class:`AjustesDeSonido`). ``None`` (el
            default) no mezcla ningún SFX — igual que
            ``AjustesDeSonido()`` sin argumentos (``pop_activado=False``).
            Sin efecto si ``carpeta_de_sonidos`` es ``None``: hace falta
            **dónde** cachear el WAV generado, y :func:`renderizar` (a
            diferencia del resto de los ``ajustes_de_*``) no asume ninguna
            carpeta por defecto — eso es una decisión de quien orquesta el
            render (:mod:`kota.api.trabajos`), no de este módulo.
        carpeta_de_sonidos: Carpeta donde cachear los SFX generados (ver
            :func:`kota.core.sonidos.obtener_pop_cacheado`). Típicamente
            :func:`kota.core.rutas.carpeta_de_sonidos_generados`. ``None``
            (el default) es "sin SFX", aunque ``ajustes_de_sonido`` los pida.

    Returns:
        ``destino``.

    Levanta:
        ErrorDeSistema: con ``codigo="narracion_requerida"`` si ``narracion``
            no existe; lo que levanten :func:`renderizar_toma`,
            :func:`unir_tomas` o :func:`mezclar_audio`.
        ErrorDeUsuario: con ``codigo="render_cancelado"`` si ``cancelar`` se
            activó antes de que terminaran todas las tomas.
    """
    if not Path(narracion).is_file():
        raise ErrorDeSistema(
            "Hace falta el audio de la narración para mezclar el video.",
            codigo=_NARRACION_REQUERIDA,
        )

    carpeta_de_trabajo = Path(carpeta_de_trabajo)
    carpeta_de_trabajo.mkdir(parents=True, exist_ok=True)
    logger.info(
        "Arrancando render: %s toma(s), destino %s, carpeta de trabajo %s.",
        len(plan.tomas),
        destino,
        carpeta_de_trabajo,
    )
    try:
        rutas_de_tomas = [
            carpeta_de_trabajo / f"toma_{indice:04d}.mp4" for indice in range(len(plan.tomas))
        ]

        # Change `zoom-alternado-y-continuo`: se calcula UNA VEZ, antes del
        # posible paralelismo de más abajo, para que cada toma sepa con qué
        # zoom arrancar sin depender de que la toma anterior ya haya
        # terminado de renderizarse (es aritmética pura sobre `plan.tomas`,
        # no necesita que el video de la toma anterior exista todavía). Sin
        # efecto fuera de `MODO_ZOOM_SUAVE` (`pop_y_zoom` no las usa).
        ajustes_efectivos = ajustes_de_movimiento or AjustesDeMovimiento()
        zooms_de_entrada = (
            _zooms_de_entrada_por_toma(
                plan.tomas,
                ajustes_efectivos.zoom_incremento_por_cuadro,
                ajustes_efectivos.zoom_maximo,
            )
            if ajustes_efectivos.modo == MODO_ZOOM_SUAVE
            else [(1.0, 1)] * len(plan.tomas)
        )

        def _renderizar_una(indice_y_toma: tuple[int, PlanDeToma]) -> None:
            indice, toma = indice_y_toma
            if cancelar is not None and cancelar.is_set():
                # Chequeo barato "entre tomas": si ya se canceló antes de
                # llegar acá, ni siquiera arrancamos el proceso de FFmpeg de
                # esta toma. Si se cancela DESPUÉS de este punto, es
                # `renderizar_toma` -> `ejecutar_ffmpeg` quien mata el
                # proceso en curso (ver el docstring de `renderizar`).
                raise ErrorDeUsuario(
                    "El render se canceló.",
                    codigo=RENDER_CANCELADO,
                )
            ass_path = _ass_de_la_toma(
                toma,
                plan.subtitulos,
                carpeta_de_trabajo,
                indice,
                ajustes_de_subtitulos=ajustes_de_subtitulos,
            )
            zoom_de_entrada, direccion_de_zoom = zooms_de_entrada[indice]
            renderizar_toma(
                toma,
                ancho,
                alto,
                plan.fps,
                ass_path,
                rutas_de_tomas[indice],
                hilos_de_encoder=hilos_de_encoder,
                ajustes_de_movimiento=ajustes_de_movimiento,
                ajustes_de_subtitulos=ajustes_de_subtitulos,
                ajustes_de_textura=ajustes_de_textura,
                semilla=plan.semilla,
                cancelar=cancelar,
                zoom_de_entrada=zoom_de_entrada,
                direccion_de_zoom=direccion_de_zoom,
            )
            logger.debug(
                "Toma %s/%s renderizada (escena %s).",
                indice + 1,
                len(plan.tomas),
                toma.numero_de_escena,
            )
            if avisar_progreso is not None:
                avisar_progreso(indice + 1, len(plan.tomas))

        if max_workers is None or max_workers <= 1:
            for item in enumerate(plan.tomas):
                _renderizar_una(item)
        else:
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                # list() para propagar la primera excepción y esperar a que
                # terminen todos los workers antes de seguir con el unido.
                list(pool.map(_renderizar_una, enumerate(plan.tomas)))

        video_unido = carpeta_de_trabajo / "video_unido.mp4"
        unir_tomas(rutas_de_tomas, video_unido)

        # SFX de pop (change `doodle-sonidos`): un evento por toma con imagen
        # (mismo criterio que `renderizar_toma` para el efecto visual "pop y
        # zoom" en MODO_POP_Y_ZOOM), en el `inicio` exacto de esa toma. Sin
        # `ajustes_de_sonido.pop_activado` o sin `carpeta_de_sonidos`, no hay
        # SFX que mezclar (ver el docstring de este parámetro más arriba).
        sfx_pop: Path | None = None
        tiempos_de_pop: list[float] = []
        if (
            ajustes_de_sonido is not None
            and ajustes_de_sonido.pop_activado
            and carpeta_de_sonidos is not None
        ):
            tiempos_de_pop = [toma.inicio for toma in plan.tomas if toma.imagen is not None]
            if tiempos_de_pop:
                sfx_pop = obtener_pop_cacheado(Path(carpeta_de_sonidos))

        destino = Path(destino)
        destino.parent.mkdir(parents=True, exist_ok=True)
        mezclar_audio(
            video_unido,
            Path(narracion),
            musica,
            volumen_musica,
            destino,
            sfx=sfx_pop,
            tiempos_de_sfx=tiempos_de_pop,
            volumen_sfx=(
                ajustes_de_sonido.volumen_pop
                if ajustes_de_sonido is not None
                else VOLUMEN_SFX_POP_POR_DEFECTO
            ),
        )

        logger.info("Render completo: %s.", destino)
        return destino
    finally:
        shutil.rmtree(carpeta_de_trabajo, ignore_errors=True)
