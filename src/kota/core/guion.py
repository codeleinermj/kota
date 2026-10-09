"""División de un guion en escenas numeradas. Función pura, sin estado.

Qué se porta del boceto (``videofacil/motor/escenas.py``)
--------------------------------------------------------------------------------
La heurística de corte, **sin cambiarle el comportamiento**: párrafos →
oraciones → partir la oración larga por comas (y si no alcanza, palabra por
palabra) → agrupar piezas hasta el objetivo → absorber la escena huérfana que
queda demasiado corta. Esa heurística está *sintonizada*: el puntaje de corte
dice "prefiero cortar cerca del punto ideal, mucho mejor si corto antes de un
conector, y nunca justo después de un ``de``/``la``/``en``". Eso no se deduce
de la nada; sale de escuchar videos mal cortados, así que se porta en vez de
reescribirse.

Lo único que cambia de forma es que cada número mágico del boceto
(``objetivo * 1.6``, ``objetivo * 0.35``, ``(0, 1, -1, 2, -2, 3, -3)``, ...)
pasa a ser una constante de módulo con nombre y un comentario sobre el efecto
de subirla o bajarla. Nombrarlos no los valida —siguen siendo los valores
elegidos a oído— pero los hace ajustables por alguien que no escribió el
código original.

Qué cambia de comportamiento: los títulos ``#``
--------------------------------------------------------------------------------
En el boceto, una línea que empieza con ``#`` simplemente desaparecía. Acá
**no se narra** (igual que antes) pero su texto se conserva como
:attr:`~kota.core.esquema.Escena.capitulo` de la primera escena que le sigue,
y además **corta** la división: el guion se parte en segmentos por título y
cada segmento se divide por separado.

El corte es lo que hace que el capítulo tenga un punto de inicio exacto. Si
una escena pudiera cruzar el límite de un título (como pasaba en el boceto),
el timestamp del capítulo caería en la mitad de una imagen y de una frase, y
no habría número de escena correcto para poner en ``00:00``.

Consecuencia esperada: para un mismo guion con títulos, Kota puede devolver
**una escena más** que el boceto por cada título intermedio. Es intencional, y
es el motivo de que los tests de división de Kota sean propios y no reutilicen
los de ``tests/caracterizacion_boceto/``.

Pureza: nada de esto lee el proyecto, escribe en disco ni mira el reloj. El
único efecto es loguear un ``warning`` cuando un título se queda sin escena
donde anclarse (un guion a medio escribir tiene que poder dividirse, así que
eso nunca es un error).
"""

from __future__ import annotations

import re
from itertools import pairwise

from kota.core.esquema import SEGUNDOS_POR_IMAGEN_POR_DEFECTO, Escena
from kota.core.registro import obtener_logger

logger = obtener_logger(__name__)

# --- Constantes de la heurística de corte (D2) -------------------------------

PALABRAS_POR_SEGUNDO = 2.5
"""Ritmo de narración en español. Más alto = escenas con más texto por imagen."""

MINIMO_PALABRAS_POR_ESCENA = 3
"""Piso del objetivo de palabras. Evita escenas de una sola palabra con
``segundos_por_imagen`` muy chico; subirlo ignora los valores más bajos."""

FACTOR_ORACION_LARGA = 1.6
"""Arriba de ``objetivo × esto`` palabras, la oración se parte. Más alto =
oraciones largas que se dejan enteras; más bajo = se parten más seguido."""

FACTOR_CIERRE_TEMPRANO = 0.5
"""Mínimo de ``objetivo`` acumulado para permitir cerrar la escena antes de
tiempo. Más alto = menos cierres tempranos y escenas más desparejas."""

FACTOR_DESBORDE = 1.5
"""Si agregar la próxima pieza pasaría ``objetivo × esto``, se cierra la escena
antes. Más alto = escenas que se van de largo; más bajo = escenas más cortas."""

FACTOR_ESCENA_HUERFANA = 0.35
"""Una escena con menos de ``objetivo × esto`` palabras se pega a la anterior.
Más alto = se absorben más colas cortas y quedan menos escenas."""

MINIMO_PALABRAS_HUERFANA = 2
"""Piso absoluto de la regla de huérfana: con menos palabras que esto, la
escena se absorbe igual aunque el objetivo sea chiquito."""

DESPLAZAMIENTOS_DE_CORTE = (0, 1, -1, 2, -2, 3, -3)
"""Cuántas palabras alrededor del corte ideal se busca un corte mejor, en orden
de preferencia. Ampliarlo busca más lejos (cortes más naturales, escenas más
desparejas); acortarlo se ciñe al reparto parejo."""

PENALIDAD_NO_CONECTOR = 2
"""Castigo por cortar donde la palabra siguiente no es un conector. Más alto =
se prioriza más cortar justo antes de un ``y``/``pero``/``porque``."""

PENALIDAD_TRAS_PALABRA_DEBIL = 3
"""Castigo por cortar justo después de una palabra débil (``de``, ``la``,
``en``). Más alto = más tolerancia a desviarse del corte ideal para evitarlo."""

CONECTORES = {
    "y", "e", "o", "u", "que", "porque", "pero", "con", "para", "como", "donde",
    "cuando", "mientras", "aunque", "sino", "ni", "si", "hasta", "desde", "sin",
    "pues", "entonces",
}  # fmt: skip
"""Palabras que, cuando arrancan la pieza siguiente, hacen de un corte un buen
corte: la idea nueva empieza ahí."""

PALABRAS_DEBILES = {
    "de", "del", "la", "el", "los", "las", "un", "una", "unos", "unas", "en",
    "a", "al", "por", "tu", "tus", "su", "sus", "mi", "mis", "y", "e", "o",
    "que", "con", "para", "se", "lo", "le", "les", "me", "te", "nos", "muy",
    "más", "mas", "no",
}  # fmt: skip
"""Palabras que no pueden quedar al final de una escena: cortar después de
ellas suena a frase interrumpida (renombrado del ``DEBILES`` del boceto)."""

MODO_AUTO = "auto"
MODO_PARRAFOS = "parrafos"

# --- Regexes con nombre ------------------------------------------------------

_TITULO_MARKDOWN = re.compile(r"^\s*#{1,6}\s*(.+)$")
"""Título markdown: ``# Introducción``, ``### Sección``. No se narra; su texto
se conserva como capítulo."""

_PREFIJO_DE_ESCENA = re.compile(
    r"^\s*\[?\s*(?:escena|scene|toma|parte)\s*\d+\s*\]?\s*[:.\-–—)]?\s*", re.I
)
"""Prefijo de guion técnico: ``Escena 3:``, ``[Toma 12]``. Portado tal cual
del ``_PREFIJO`` del boceto."""

_VINETAS_Y_CITAS = re.compile(r"^[>*•\-\s]+")
"""Viñetas y marcas de cita al principio de la línea."""

_INDICACIONES = re.compile(r"\[[^\]]*\]")
"""Indicaciones de puesta en escena: ``[música épica]`` no se lee."""

_SEPARADOR_DE_PARRAFOS = re.compile(r"\n\s*\n")
"""Línea en blanco entre párrafos."""

_FIN_DE_ORACION = re.compile(r"(?<=[.!?…])\s+")
_FIN_DE_CLAUSULA = re.compile(r"(?<=[,;:])\s+")
_ESPACIOS = re.compile(r"\s+")

# Un segmento del guion: el título que lo abre (o `None`) y sus líneas crudas.
_Segmento = tuple[str | None, list[str]]


# --- Limpieza y párrafos -----------------------------------------------------


def _limpiar_linea(linea: str) -> str:
    """Quita viñetas, prefijo de escena y marcadores ``**``/``__`` de una línea.

    Los títulos ``#`` ya **no** se descartan acá (el boceto los borraba en
    este punto): se manejan antes, en la segmentación, para poder quedarse con
    su texto.
    """
    sin_vineta = _VINETAS_Y_CITAS.sub("", linea.strip())
    sin_prefijo = _PREFIJO_DE_ESCENA.sub("", sin_vineta)
    return sin_prefijo.replace("**", "").replace("__", "").strip()


def _es_linea_de_titulo(linea: str) -> bool:
    """``True`` si la línea es un título markdown (no se narra y corta)."""
    return linea.lstrip().startswith("#")


def _titulo_de_linea(linea: str) -> str:
    """Texto del título de ``linea``, o ``""`` si el título no tiene texto.

    ``""`` cubre los casos degenerados (``#``, ``###`` solos): la línea sigue
    sin narrarse y sigue cortando, pero no hay capítulo que anclar.
    """
    coincidencia = _TITULO_MARKDOWN.match(linea)
    if coincidencia is None:
        return ""
    texto = coincidencia.group(1).strip()
    return texto if texto.strip("#").strip() else ""


def _segmentar_por_titulo(texto: str) -> list[_Segmento]:
    """Parte ``texto`` en segmentos, uno por título, conservando su texto.

    El primer segmento tiene título ``None`` (lo que hay antes del primer
    título). Las líneas de título no entran en ningún segmento: no se narran.
    """
    segmentos: list[_Segmento] = [(None, [])]
    for linea in texto.split("\n"):
        if _es_linea_de_titulo(linea):
            segmentos.append((_titulo_de_linea(linea) or None, []))
            continue
        segmentos[-1][1].append(linea)
    return segmentos


def _parrafos(lineas: list[str], *, separar_por_linea_en_blanco: bool) -> list[str]:
    """Convierte las líneas de un segmento en párrafos limpios.

    ``separar_por_linea_en_blanco`` se decide **una vez sobre el texto
    completo** y se pasa igual a todos los segmentos: si se decidiera por
    segmento, agregar un título cambiaría la forma de cortar de los párrafos
    vecinos (gotcha de D3).
    """
    texto = "\n".join(lineas)
    bloques = (
        _SEPARADOR_DE_PARRAFOS.split(texto) if separar_por_linea_en_blanco else texto.split("\n")
    )
    salida: list[str] = []
    for bloque in bloques:
        unido = " ".join(
            limpia for limpia in (_limpiar_linea(cruda) for cruda in bloque.split("\n")) if limpia
        )
        unido = _ESPACIOS.sub(" ", _INDICACIONES.sub("", unido)).strip()
        if unido:
            salida.append(unido)
    return salida


# --- Heurística de corte (portada del boceto) --------------------------------


def _oraciones(parrafo: str) -> list[str]:
    """Parte un párrafo en oraciones (corta después de ``.``, ``!``, ``?``, ``…``)."""
    return [oracion.strip() for oracion in _FIN_DE_ORACION.split(parrafo) if oracion.strip()]


def _partir_palabras(palabras: list[str], objetivo: int) -> list[str]:
    """Parte una lista de palabras en trozos parejos de ~``objetivo`` palabras.

    Prefiere cortar justo antes de un conector y evita cortar justo después de
    una palabra débil, buscando dentro de :data:`DESPLAZAMIENTOS_DE_CORTE` el
    corte con menor puntaje (menor es mejor).
    """
    cantidad_de_trozos = max(1, round(len(palabras) / objetivo))
    tamano = len(palabras) / cantidad_de_trozos
    normalizadas = [palabra.lower().strip(",;:") for palabra in palabras]

    cortes: list[int] = []
    for indice_de_trozo in range(1, cantidad_de_trozos):
        ideal = round(indice_de_trozo * tamano)
        mejor_puntaje: int | None = None
        mejor_corte: int | None = None
        for desplazamiento in DESPLAZAMIENTOS_DE_CORTE:
            candidato = ideal + desplazamiento
            if not (cortes[-1] if cortes else 0) < candidato < len(palabras):
                continue
            puntaje = (
                abs(desplazamiento)
                + (0 if normalizadas[candidato] in CONECTORES else PENALIDAD_NO_CONECTOR)
                + (
                    PENALIDAD_TRAS_PALABRA_DEBIL
                    if normalizadas[candidato - 1] in PALABRAS_DEBILES
                    else 0
                )
            )
            if mejor_puntaje is None or puntaje < mejor_puntaje:
                mejor_puntaje, mejor_corte = puntaje, candidato
        if mejor_corte is not None:
            cortes.append(mejor_corte)

    limites = [0, *cortes, len(palabras)]
    return [" ".join(palabras[desde:hasta]) for desde, hasta in pairwise(limites) if hasta > desde]


def _partir_larga(oracion: str, objetivo: int) -> list[str]:
    """Parte una oración demasiado larga: primero por comas, después por palabras."""
    if len(oracion.split()) <= objetivo * FACTOR_ORACION_LARGA:
        return [oracion]

    salida: list[str] = []
    for trozo in (t.strip() for t in _FIN_DE_CLAUSULA.split(oracion) if t.strip()):
        palabras = trozo.split()
        if len(palabras) <= objetivo * FACTOR_ORACION_LARGA:
            salida.append(trozo)
        else:
            salida += _partir_palabras(palabras, objetivo)
    return salida


def _termina_en_oracion_completa(pieza: str) -> bool:
    """``True`` si ``pieza`` termina con puntuación de fin de oración.

    Distingue una pieza que **cierra una idea** (una oración entera, tal
    como la separó :func:`_oraciones`) de una pieza que es solo un **trozo**
    de una oración demasiado larga que :func:`_partir_larga` tuvo que
    cortar por comas o por palabras — esos trozos terminan en coma, punto y
    coma, o sin puntuación, nunca en ``.``/``!``/``?``/``…``. La distinción
    es la que usa :func:`_agrupar` para decidir cuándo conviene cerrar la
    escena ya, en vez de seguir sumando piezas hasta el objetivo completo.
    """
    return pieza.rstrip().endswith((".", "!", "?", "…"))


def _agrupar(piezas: list[str], objetivo: int) -> list[str]:
    """Junta piezas consecutivas en escenas de ~``objetivo`` palabras.

    Preferencia fuerte por cerrar la escena justo después de una oración
    **completa**, en cuanto se pasó el piso de "no huérfana" — en vez de
    seguir sumando la oración siguiente solo porque todavía entra en el
    presupuesto de palabras (bug real, reportado por el usuario con su
    propio guion: una escena terminaba juntando "impusieron el corralito...
    bancos" con "miles de personas salieron a protestar", dos ideas
    distintas que un usuario ilustra con dos imágenes distintas, pero que
    Kota mostraba con una sola durante toda la escena). Una escena con una
    sola oración completa sigue siendo, con esta regla, el resultado más
    común para narración con oraciones de longitud normal; el objetivo de
    palabras pasa a ser un techo que rara vez se alcanza sumando más de una
    oración, no un piso que haya que rellenar juntando las que hagan falta.

    Los trozos de una oración demasiado larga (los que **no** terminan en
    punto/exclamación/interrogación/puntos suspensivos, ver
    :func:`_termina_en_oracion_completa`) siguen juntándose entre sí sin este
    freno: son fragmentos de una sola idea que ya se decidió partir, no
    ideas distintas.
    """
    escenas: list[str] = []
    actual: list[str] = []
    acumuladas = 0
    piso_de_no_huerfana = max(MINIMO_PALABRAS_HUERFANA, objetivo * FACTOR_ESCENA_HUERFANA)

    for pieza in piezas:
        palabras_de_la_pieza = len(pieza.split())
        cierre_temprano = (
            actual
            and acumuladas >= objetivo * FACTOR_CIERRE_TEMPRANO
            and acumuladas + palabras_de_la_pieza > objetivo * FACTOR_DESBORDE
        )
        cierre_de_oracion_completa = (
            actual
            and acumuladas >= piso_de_no_huerfana
            and _termina_en_oracion_completa(actual[-1])
        )
        if cierre_temprano or cierre_de_oracion_completa:
            escenas.append(" ".join(actual))
            actual, acumuladas = [], 0

        actual.append(pieza)
        acumuladas += palabras_de_la_pieza
        if acumuladas >= objetivo:
            escenas.append(" ".join(actual))
            actual, acumuladas = [], 0

    if actual:
        escenas.append(" ".join(actual))
    return escenas


def _absorber_huerfanas(
    textos: list[str], grupos: list[int], objetivo: int
) -> tuple[list[str], list[int]]:
    """Pega a la escena anterior las escenas demasiado cortas.

    Se aplica **dentro del segmento**, así que nunca cruza un límite de
    capítulo: una cola corta al final de un capítulo no se pega al comienzo
    del siguiente (D3).

    ``grupos`` viaja en paralelo a ``textos`` (un id de párrafo de origen por
    texto, ver :func:`_textos_y_grupos_del_segmento`). Cuando una escena
    huérfana se pega a la anterior, su grupo se descarta: la escena
    fusionada conserva el grupo de la escena anterior, porque a partir de la
    fusión son un solo bloque de narración (una sola `Escena`, con su propio
    audio íntegro) — no dos bloques que haya que sintetizar por separado.
    """
    minimo = max(MINIMO_PALABRAS_HUERFANA, objetivo * FACTOR_ESCENA_HUERFANA)
    unidas: list[str] = []
    grupos_unidos: list[int] = []
    for texto, grupo in zip(textos, grupos, strict=True):
        if unidas and len(texto.split()) < minimo:
            unidas[-1] += " " + texto
        else:
            unidas.append(texto)
            grupos_unidos.append(grupo)
    return unidas, grupos_unidos


def _textos_y_grupos_del_segmento(
    parrafos: list[str], objetivo: int, primer_grupo: int
) -> tuple[list[str], list[int], int]:
    """Divide los párrafos de un segmento en textos de escena (modo ``auto``).

    Devuelve, además de los textos, el id de grupo de párrafo de origen de
    cada uno (ver :attr:`~kota.core.esquema.Escena.grupo_de_sintesis`) y el
    próximo id libre, para que el llamador siga numerando entre segmentos.
    """
    textos: list[str] = []
    grupos: list[int] = []
    grupo_actual = primer_grupo
    for parrafo in parrafos:
        piezas = [
            pieza for oracion in _oraciones(parrafo) for pieza in _partir_larga(oracion, objetivo)
        ]
        nuevos = _agrupar(piezas, objetivo)
        textos += nuevos
        grupos += [grupo_actual] * len(nuevos)
        grupo_actual += 1
    textos, grupos = _absorber_huerfanas(textos, grupos, objetivo)
    return textos, grupos, grupo_actual


# --- API pública -------------------------------------------------------------


def palabras_objetivo_por_escena(segundos_por_imagen: float) -> int:
    """Palabras que se apunta a meter en cada escena para ese ritmo de imagen."""
    objetivo = round(float(segundos_por_imagen) * PALABRAS_POR_SEGUNDO)
    return max(MINIMO_PALABRAS_POR_ESCENA, objetivo)


def dividir_guion(
    texto: str,
    *,
    segundos_por_imagen: float = SEGUNDOS_POR_IMAGEN_POR_DEFECTO,
    modo: str = MODO_AUTO,
) -> list[Escena]:
    """Convierte ``texto`` en escenas numeradas consecutivamente desde 1.

    Args:
        texto: El guion crudo, con títulos, negritas e indicaciones. ``None``,
            vacío o solo espacios devuelve ``[]``, nunca una excepción.
        segundos_por_imagen: Cuántos segundos de narración cubre cada escena.
            Define el objetivo de palabras por escena.
        modo: :data:`MODO_AUTO` (default) corta por oraciones apuntando al
            objetivo de palabras; :data:`MODO_PARRAFOS` hace una escena por
            párrafo. Cualquier otro valor se trata como ``auto``, igual que en
            el boceto.

    Returns:
        Las escenas, numeradas ``1..n``. La primera escena de cada segmento
        abierto por un título lleva ese título en ``capitulo``; las demás
        llevan ``None``.
    """
    normalizado = (texto or "").replace("\r\n", "\n")
    separar_por_linea_en_blanco = bool(_SEPARADOR_DE_PARRAFOS.search(normalizado))
    objetivo = palabras_objetivo_por_escena(segundos_por_imagen)

    escenas: list[Escena] = []
    titulo_pendiente: str | None = None
    siguiente_grupo = 0

    for titulo, lineas in _segmentar_por_titulo(normalizado):
        if titulo:
            if titulo_pendiente is not None:
                logger.warning(
                    "El título «%s» no tiene narración propia: el capítulo arranca en «%s».",
                    titulo_pendiente,
                    titulo,
                )
            titulo_pendiente = titulo

        parrafos = _parrafos(lineas, separar_por_linea_en_blanco=separar_por_linea_en_blanco)
        if modo == MODO_PARRAFOS:
            textos = parrafos
            grupos = list(range(siguiente_grupo, siguiente_grupo + len(textos)))
            siguiente_grupo += len(textos)
        else:
            textos, grupos, siguiente_grupo = _textos_y_grupos_del_segmento(
                parrafos, objetivo, siguiente_grupo
            )
        if not textos:
            continue

        for posicion, (texto_de_escena, grupo) in enumerate(zip(textos, grupos, strict=True)):
            escenas.append(
                Escena(
                    numero=len(escenas) + 1,
                    texto=texto_de_escena,
                    capitulo=titulo_pendiente if posicion == 0 else None,
                    grupo_de_sintesis=grupo,
                )
            )
        titulo_pendiente = None

    if titulo_pendiente is not None:
        logger.warning(
            "Se descarta el título «%s»: no hay narración después de él.", titulo_pendiente
        )

    return escenas


def capitulos(escenas: list[Escena]) -> list[tuple[int, str]]:
    """Pares ``(numero_de_escena, titulo)`` de las escenas que abren capítulo.

    Es la lista derivada que van a consumir los capítulos de YouTube. Se
    calcula a pedido en vez de persistirse, para que no pueda
    desincronizarse de las escenas al re-dividir el guion (D3).
    """
    return [(escena.numero, escena.capitulo) for escena in escenas if escena.capitulo]
