"""Genera un archivo ``.ass`` a partir de un :class:`~kota.core.plan_de_render.PlanDeSubtitulo`.

ASS/libass, no overlays PNG por línea (decisión ya tomada en ``PLAN.md``)
--------------------------------------------------------------------------------
El boceto quemaba cada subtítulo dibujando un PNG por línea y componiéndolo
con FFmpeg, un costo casi cuadrático en la cantidad de líneas. El FFmpeg que
usa Kota (ver :mod:`kota.core.ffmpeg`) ya trae ``libass`` compilado, así que
generar un único archivo de texto ``.ass`` y quemarlo con el filtro ``ass=``
es más simple, más rápido y no deja cientos de PNG temporales.

Alcance de este change: texto plano, sin karaoke
--------------------------------------------------------------------------------
Un evento ``Dialogue`` por :class:`~kota.core.plan_de_render.PlanDeSubtitulo`,
centrado abajo, sin resaltar palabras ni animar nada. El karaoke por palabra
(``\\k``) y la fuente manuscrita OFL son de ``doodle-textura-y-subtitulos``
(Fase 3): ese change reemplaza el estilo por defecto acá, no la forma del
archivo.

Por qué una fuente del sistema y no una vendorizada
--------------------------------------------------------------------------------
``FUENTE_POR_DEFECTO`` es un nombre de familia tipográfica (``Arial``) que
``libass``/``fontconfig`` resuelven contra las fuentes ya instaladas en el
sistema operativo. Vendorizar una fuente manuscrita OFL y apuntar ``.ass`` a
esa ruta es trabajo de estilo (Fase 3); acá alcanza con que el texto se vea
legible con lo que ya hay instalado en cualquier Windows.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from kota.core.errores import ErrorDeSistema
from kota.core.plan_de_render import PlanDeSubtitulo
from kota.core.registro import obtener_logger

logger = obtener_logger(__name__)

ANCHO_16_9 = 1920
ALTO_16_9 = 1080
"""Resolución de referencia (``PlayResX``/``PlayResY``) para el formato 16:9,
el único que arma Kota hoy. Son parámetros de :func:`generar_ass` (y no
constantes leídas desde adentro) para que un formato distinto — vertical,
cuadrado — no tenga que tocar este módulo, solo pasar otros valores."""

FUENTE_POR_DEFECTO = "Arial"
TAMANO_DE_FUENTE_POR_DEFECTO = 64
MARGEN_INFERIOR_POR_DEFECTO = 60
"""Distancia (px, a la resolución de referencia) entre el borde inferior del
cuadro y la línea de base del subtítulo."""

_ALINEACION_ABAJO_CENTRO = 2
"""Valor ``Alignment`` de ASS (numpad-style): 2 = abajo, centrado."""

_ENCABEZADO = """[Script Info]
ScriptType: v4.00+
PlayResX: {ancho}
PlayResY: {alto}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, \
BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, \
BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{fuente},{tamano},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,\
0,0,0,0,100,100,0,0,1,3,1,{alineacion},40,40,{margen_inferior},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _formatear_tiempo(segundos: float) -> str:
    """Convierte segundos a la marca de tiempo ``H:MM:SS.cc`` que usa ASS.

    ASS trabaja en centésimas de segundo (dos dígitos), no milisegundos. Un
    tiempo negativo (no debería llegar acá, pero un ``desplazamiento``
    negativo aguas arriba es un error de quien arma el plan, no de este
    módulo) se recorta a cero: un evento con tiempos negativos hace que
    ``libass`` descarte el archivo entero, y preferimos un subtítulo corrido
    a que no aparezca ninguno.
    """
    segundos = max(0.0, segundos)
    centesimas_totales = round(segundos * 100)
    horas, resto = divmod(centesimas_totales, 360000)
    minutos, resto = divmod(resto, 6000)
    segs, centesimas = divmod(resto, 100)
    return f"{horas}:{minutos:02d}:{segs:02d}.{centesimas:02d}"


def _escapar_texto(texto: str) -> str:
    """Escapa lo mínimo indispensable para que el texto no rompa el parser de ASS.

    Las llaves ``{`` ``}`` delimitan códigos de override (``{\\b1}``) en ASS:
    un subtítulo que las trajera tal cual (texto copiado de un guion con
    llaves, poco probable pero posible) alteraría el formato en vez de
    mostrarse como texto. Los saltos de línea se convierten a ``\\N``, el
    salto "duro" de ASS (un ``\\n`` literal se ignora salvo que el estilo
    tenga ``WrapStyle: 0``, y acá dependemos de ``\\N`` explícito).
    """
    return texto.replace("{", "(").replace("}", ")").replace("\n", "\\N")


def generar_ass(
    subtitulos: Sequence[PlanDeSubtitulo],
    destino: Path,
    *,
    ancho: int = ANCHO_16_9,
    alto: int = ALTO_16_9,
    fuente: str = FUENTE_POR_DEFECTO,
    tamano_de_fuente: int = TAMANO_DE_FUENTE_POR_DEFECTO,
    margen_inferior: int = MARGEN_INFERIOR_POR_DEFECTO,
) -> Path:
    """Escribe un archivo ``.ass`` con un evento ``Dialogue`` por subtítulo.

    Args:
        subtitulos: Los grupos a quemar, en cualquier orden (se ordenan por
            ``inicio`` antes de escribir: ``libass`` no exige orden pero un
            archivo ordenado es más fácil de inspeccionar a mano).
        destino: Ruta del archivo ``.ass`` a escribir (se crean los
            directorios intermedios si hace falta).
        ancho, alto: Resolución de referencia (``PlayResX``/``PlayResY``).
        fuente, tamano_de_fuente, margen_inferior: Parámetros del único
            estilo (``Default``) que define este módulo.

    Returns:
        ``destino``, para poder encadenar la llamada.

    Levanta:
        ErrorDeSistema: con ``codigo="escritura_de_subtitulos_fallida"`` ante
            cualquier ``OSError`` al escribir el archivo.
    """
    ordenados = sorted(subtitulos, key=lambda subtitulo: subtitulo.inicio)

    lineas = [
        _ENCABEZADO.format(
            ancho=ancho,
            alto=alto,
            fuente=fuente,
            tamano=tamano_de_fuente,
            alineacion=_ALINEACION_ABAJO_CENTRO,
            margen_inferior=margen_inferior,
        )
    ]
    for subtitulo in ordenados:
        inicio = _formatear_tiempo(subtitulo.inicio)
        fin = _formatear_tiempo(subtitulo.fin)
        texto = _escapar_texto(subtitulo.texto)
        lineas.append(f"Dialogue: 0,{inicio},{fin},Default,,0,0,0,,{texto}\n")

    destino = Path(destino)
    try:
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text("".join(lineas), encoding="utf-8")
    except OSError as excepcion_original:
        raise ErrorDeSistema(
            "No se pudo escribir el archivo de subtítulos.",
            codigo="escritura_de_subtitulos_fallida",
        ) from excepcion_original

    logger.debug("Subtítulos ASS generados en %s (%s evento(s)).", destino, len(ordenados))
    return destino
