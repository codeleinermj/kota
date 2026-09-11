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
centrado abajo. El karaoke por palabra (``\\k``, resaltado que avanza en
sincronía con la voz) no se implementa: ``doodle-textura-y-subtitulos`` (ver
abajo) solo agrega un resaltado **estático** de la palabra clave del grupo,
no animado.

Por qué una fuente del sistema por defecto, y la manuscrita como opt-in
--------------------------------------------------------------------------------
``FUENTE_POR_DEFECTO`` sigue siendo ``Arial``: un nombre de familia que
``libass`` resuelve contra las fuentes ya instaladas en el sistema operativo,
sin depender de ningún archivo vendorizado. Eso es lo que sigue produciendo
:func:`generar_ass` para quien no pasa ``fuente`` — la garantía de que un
preset sin configuración de subtítulos (``estilos-como-presets``, el "no-op")
da exactamente el mismo ``.ass`` que antes de este change.

Fuente manuscrita vendorizada (change ``doodle-textura-y-subtitulos``)
--------------------------------------------------------------------------------
:data:`FUENTE_MANUSCRITA` (``"Patrick Hand"``, de Google Fonts, licencia OFL
1.1 vendorizada en ``assets/fuentes/``) es el nombre de familia que reporta el
propio archivo ``.ttf`` (verificado con ``PIL.ImageFont.truetype(...).getname()``
— no asumido a partir del nombre de archivo, que podría no coincidir). Ese
nombre va en ``Fontname:`` del estilo ``.ass``, pero **eso solo no alcanza**
para que aparezca en el video: ver el gotcha real abajo.

Gotcha real, encontrado corriendo un render de prueba (no algo que se pueda
saber leyendo el código)
--------------------------------------------------------------------------------
El ``.ass`` no embebe la fuente: solo nombra la familia. ``libass``, en el
FFmpeg empaquetado, usa el proveedor de fuentes ``directwrite`` (con GDI)
en Windows, que resuelve nombres de familia contra las fuentes **instaladas
en el sistema** — y ``Patrick Hand`` vendorizada en ``assets/fuentes/`` no lo
está. Sin ayuda, ``fontselect: (Patrick Hand, 400, 0) -> ArialMT`` — cae en
Arial en silencio, sin ningún error, así que el bug es invisible leyendo
código o logs en modo normal.

La forma correcta (verificada corriendo FFmpeg de verdad con
``-loglevel verbose`` y comparando el frame renderizado, no asumida) es pasar
``fontsdir=<carpeta>`` como opción del filtro ``ass=`` (mismo mecanismo que
``subtitles=``): con eso, ``fontselect: (Patrick Hand, 400, 0) ->
PatrickHand-Regular`` y el glyph que sale es el de la fuente manuscrita real.
La alternativa —registrar la fuente en la caché de ``fontconfig`` del
sistema (``fc-cache``)— fue descartada: requeriría tocar el sistema del
usuario en cada instalación, mientras que ``fontsdir`` es una opción del
filtro que no deja rastro fuera del proceso de FFmpeg. :mod:`kota.core.render`
es quien arma esa opción (ver su docstring, "fontsdir del filtro ``ass=``"),
porque es quien ya arma el resto del filtergraph; este módulo solo necesita
que el ``Fontname:`` del ``.ass`` sea el nombre de familia correcto.

Advertencia benigna de ``fontsdir`` con la carpeta completa
--------------------------------------------------------------------------------
``assets/fuentes/`` también tiene ``PatrickHand-OFL.txt`` (el texto de la
licencia OFL, que tiene que viajar junto al ``.ttf``). ``fontsdir`` prueba
**cada archivo** de la carpeta como fuente candidata, así que el ``.txt``
produce ``Error opening memory font 'PatrickHand-OFL.txt'`` en el log de
FFmpeg — verificado que es inofensivo: el ``.ttf`` de al lado se resuelve
igual (``fontselect`` lo confirma) y el frame sale correcto. No hace falta
mover la licencia a otro lado por esto.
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

CARPETA_DE_FUENTES_VENDORIZADAS = Path(__file__).resolve().parents[3] / "assets" / "fuentes"
"""``<raíz del repo>/assets/fuentes``: donde vive ``PatrickHand-Regular.ttf``
(+ su licencia OFL). Es el valor que hay que pasarle como ``fontsdir=`` al
filtro ``ass=`` (ver "Gotcha real..." en el docstring del módulo).

Decisión mía, a revisar: se resuelve subiendo desde este archivo
(``src/kota/core/subtitulos_ass.py`` -> ``core`` -> ``kota`` -> ``src`` ->
raíz del repo) en vez de vivir dentro de ``src/kota/`` como dato empaquetado.
Funciona para un checkout del repo y una instalación editable (``pip install
-e .``), que es como corre Kota hoy; **no** sobrevive un ``wheel`` instalado
normal (ni el ``sdist`` de ``pyproject.toml``, que no incluye ``assets/``)
porque esa carpeta queda fuera de lo que empaqueta ``hatchling``. Si Kota
llega a empaquetarse para un usuario final (``PLAN.md`` menciona PyInstaller),
hace falta mover ``assets/`` a ``src/kota/assets/`` y declararla como dato del
paquete — postergado a propósito para no tocar la estructura de carpetas que
ya armó el usuario para este change."""

FUENTE_MANUSCRITA = "Patrick Hand"
"""Nombre de familia tipográfica de ``PatrickHand-Regular.ttf`` — el que
reporta el propio archivo (verificado con
``PIL.ImageFont.truetype(...).getname()``, no asumido desde el nombre de
archivo), y el que tiene que coincidir con ``Fontname:`` en el ``.ass`` para
que ``fontselect`` la resuelva (ver el docstring del módulo)."""

COLOR_ASS_ROJO = "&H0000FF&"
COLOR_ASS_BLANCO = "&HFFFFFF&"
"""Colores en el formato ``&HBBGGRR&`` de ASS — **BGR, no RGB** (error común
que ``PLAN.md`` pide verificar explícitamente). Rojo puro en RGB es
``(255,0,0)``; en BGR con byte alto primero es ``00 00 FF``, de ahí
``&H0000FF&``. Es el color de alarma que ``PLAN.md`` documenta como patrón de
4 de las 5 referencias, para la palabra clave de un grupo de subtítulo
(:data:`~kota.core.plan_de_render.PlanDeSubtitulo.indice_palabra_clave`).
``COLOR_ASS_BLANCO`` es al que vuelve el texto después de la palabra
resaltada — mismo blanco que ``PrimaryColour`` en :data:`_ENCABEZADO`."""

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


def _texto_con_palabra_clave(subtitulo: PlanDeSubtitulo, color_de_palabra_clave: str | None) -> str:
    """Arma el texto ``Dialogue``, resaltando la palabra clave si corresponde.

    ``subtitulo.texto`` es siempre palabras unidas por un único espacio (ver
    :func:`kota.core.plan_de_render.construir_plan_de_subtitulos`), así que
    partir por ``" "`` reconstruye exactamente las mismas palabras que
    indexa :attr:`~kota.core.plan_de_render.PlanDeSubtitulo.indice_palabra_clave`.
    Cada palabra se escapa por separado (:func:`_escapar_texto`) antes de
    envolver la clave en los tags de color, para que escapar no se coma las
    llaves ``{}`` que sí queremos conservar.

    Sin ``color_de_palabra_clave`` (``None``, el default de :func:`generar_ass`)
    o sin ``indice_palabra_clave`` en el subtítulo, no agrega ningún tag: es
    el texto plano de siempre.
    """
    palabras = [_escapar_texto(palabra) for palabra in subtitulo.texto.split(" ")]
    indice = subtitulo.indice_palabra_clave
    if color_de_palabra_clave is not None and indice is not None and 0 <= indice < len(palabras):
        palabras[indice] = (
            f"{{\\c{color_de_palabra_clave}}}{palabras[indice]}{{\\c{COLOR_ASS_BLANCO}}}"
        )
    return " ".join(palabras)


def generar_ass(
    subtitulos: Sequence[PlanDeSubtitulo],
    destino: Path,
    *,
    ancho: int = ANCHO_16_9,
    alto: int = ALTO_16_9,
    fuente: str = FUENTE_POR_DEFECTO,
    tamano_de_fuente: int = TAMANO_DE_FUENTE_POR_DEFECTO,
    margen_inferior: int = MARGEN_INFERIOR_POR_DEFECTO,
    color_de_palabra_clave: str | None = None,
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
            estilo (``Default``) que define este módulo. Un ``fuente``
            distinto de :data:`FUENTE_POR_DEFECTO` (por ejemplo
            :data:`FUENTE_MANUSCRITA`) solo se ve si quien arma el filtro
            ``ass=`` le agrega ``fontsdir=`` apuntando a
            :data:`CARPETA_DE_FUENTES_VENDORIZADAS` — ver el gotcha en el
            docstring del módulo; este módulo no arma ese filtro.
        color_de_palabra_clave: Tag de color ASS (formato ``&HBBGGRR&`` —
            ver :data:`COLOR_ASS_ROJO`) para la palabra
            :attr:`~kota.core.plan_de_render.PlanDeSubtitulo.indice_palabra_clave`
            de cada subtítulo. ``None`` (el default) no resalta nada: texto
            plano, igual que antes de ``doodle-textura-y-subtitulos`` — la
            garantía de que un preset sin configuración de subtítulos
            produce el mismo ``.ass`` que siempre.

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
        texto = _texto_con_palabra_clave(subtitulo, color_de_palabra_clave)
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
