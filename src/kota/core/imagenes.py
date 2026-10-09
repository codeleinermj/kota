"""Correspondencia 1:1 entre escenas e imágenes, por **número** de escena.

El bug que este módulo arregla (D4)
--------------------------------------------------------------------------------
El boceto repartía las imágenes **proporcionalmente**: con menos imágenes que
escenas, la escena ``i`` recibía la imagen ``i * n_img // n_escenas``. Con 200
escenas y 199 imágenes (falta **una**, el generador no la produjo), eso le da a
casi todas las escenas la imagen de la escena anterior: un hueco local se
convierte en un desfase global de ~75% del video, y en silencio.

Acá el emparejamiento es **por número, no por posición**: la escena 47 usa la
imagen cuyo nombre contiene el número 47, y si no hay ninguna, la escena 47
queda sin imagen y **ninguna otra escena se entera**. Cada asignación se
calcula en función de una sola escena, nunca del total, que es exactamente la
propiedad que el reparto proporcional no tiene.

Aviso: la convención de nombre de archivo es una **apuesta sin evidencia** (D5)
--------------------------------------------------------------------------------
**No hay evidencia real de cómo nombra Google Flow las descargas.** Nadie
verificó todavía un archivo bajado de Flow. Los patrones de
:data:`_PATRONES_DE_NUMERO` están diseñados para cubrir variantes plausibles
(``047.png``, ``escena_047.png``, ``img (47).png``, ``Flow_2026-03-01_047.png``,
...), no para describir un hecho confirmado.

Cuando haya un nombre real a la vista, **el único lugar a cambiar es
:data:`_PATRONES_DE_NUMERO`**: ni el esquema, ni el emparejamiento, ni el
pedido de prompts dependen de la forma del nombre.

Limitación conocida y asumida: ``2026-03-01_047.png`` (fecha adelante, sin
prefijo de herramienta) matchea "número al inicio" y se lee **2026**. Es el
precio de soportar ``047_v2.png`` (el usuario regeneró la escena 47), y el
costo está acotado por diseño: ese archivo aparece en ``imagenes_sin_escena``,
la escena 47 aparece en ``escenas_sin_imagen``, y el resto del video no se
mueve ni un frame. Un nombre mal leído cuesta una imagen, nunca el 75% del
video.

Faltantes, sobrantes y duplicadas son **advertencia, nunca excepción** (D6): el
escenario normal del usuario *es* tener faltantes (baja 200 imágenes a mano y
alguna no se generó), así que un error fatal ahí significaría "no podés ver tu
video hasta que esté perfecto".
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from kota.core.esquema import Escena
from kota.core.registro import obtener_logger

logger = obtener_logger(__name__)

EXTENSIONES_DE_IMAGEN = frozenset(
    {".png", ".jpg", ".jpeg", ".jfif", ".webp", ".bmp", ".gif", ".avif", ".tif", ".tiff"}
)
"""Extensiones que se consideran imagen (portadas del boceto). Un archivo con
otra extensión (``Thumbs.db``, ``notas.txt``) se filtra antes de emparejar y
**no** se reporta como sobrante: no es un problema del usuario."""

EXTENSIONES_DE_VIDEO = frozenset({".mp4", ".mov", ".webm", ".m4v"})
"""Extensiones que se consideran un clip de video en vez de una imagen (change
``mezclar-video-e-imagenes``): una escena puede ilustrarse con un clip corto
en vez de una foto fija —típicamente generado a la misma duración que
``segundos_por_imagen``—, sin que el emparejamiento por número le importe cuál
de los dos es. Quién sí distingue entre uno y otro es
:mod:`kota.core.render`, al decidir cómo tratar cada toma (loop de una imagen
fija vs. reproducir el clip)."""

_PARTES_CON_NUMEROS = re.compile(r"(\d+)")
_SOLO_LETRAS = re.compile(r"[^a-z]")

_SUFIJO_DUPLICADO = re.compile(r"^(?P<base>.*\d.*?)\s*\(\s*\d+\s*\)$")
"""Sufijo de duplicado del navegador: ``047 (1).png`` es otra copia de ``047``.

La condición ``.*\\d.*?`` —que el resto del nombre ya tenga dígitos— es la que
evita romper ``img (47).png``, donde el paréntesis **es** el número de escena.
"""

_PATRONES_DE_NUMERO = (
    re.compile(r"^(\d+)$"),
    re.compile(
        r"^(?:escena|scene|toma|shot|img|imagen|image|frame|pic|prompt)[\s_\-.]*(\d+)$",
        re.I,
    ),
    re.compile(r"^.*\((\d+)\)$"),
    re.compile(r"^(\d+)[\s_\-.].*$"),
    re.compile(r"^.*?(\d+)\D*$"),
)
"""Patrones probados **en orden de prioridad** sobre el nombre sin extensión.

Gana el primero que matchea:

1. ``047`` — solo el número.
2. ``escena_047``, ``Escena 47``, ``img-47``, ``imagen47`` — prefijo conocido.
3. ``img (47)`` — el número entre paréntesis.
4. ``047_v2``, ``047 - caballo`` — número al inicio, seguido de separador.
5. Último grupo de dígitos del nombre (``Flow_2026-03-01_047`` → 47).

El fallback mira el **final** porque los nombres que generan las herramientas
llevan su basura adelante (prefijo de la app, fecha, hash) y lo que identifica
la pieza queda atrás. Pero el patrón 4 va **antes** del fallback, porque
``047_v2.png`` tiene que leerse 47 y no 2.

Este es el único lugar a tocar cuando haya un nombre real de Google Flow a la
vista (D5).
"""


def orden_natural(nombre: str) -> list[int | str]:
    """Clave de orden natural: ``img (2).png`` antes que ``img (10).png``.

    Portada del boceto. Ignora espacios y signos, y compara los tramos de
    dígitos como números, no como texto. Se usa para que cualquier resultado
    que dependa del orden de los archivos sea **reproducible**: un render que
    cambia de imagen entre dos corridas es imposible de debuggear.
    """
    return [
        int(parte) if parte.isdigit() else _SOLO_LETRAS.sub("", parte.lower())
        for parte in _PARTES_CON_NUMEROS.split(nombre)
    ]


def es_imagen(nombre: str) -> bool:
    """``True`` si la extensión de ``nombre`` está en :data:`EXTENSIONES_DE_IMAGEN`."""
    return Path(nombre).suffix.lower() in EXTENSIONES_DE_IMAGEN


def es_video(nombre: str) -> bool:
    """``True`` si la extensión de ``nombre`` está en :data:`EXTENSIONES_DE_VIDEO`."""
    return Path(nombre).suffix.lower() in EXTENSIONES_DE_VIDEO


def es_medio_visual(nombre: str) -> bool:
    """``True`` si ``nombre`` es una imagen o un clip de video: candidato válido
    para ilustrar una escena. El emparejamiento por número (:func:`emparejar_por_numero`)
    no distingue entre los dos; :mod:`kota.core.render` sí, al renderizar la toma."""
    return es_imagen(nombre) or es_video(nombre)


def numero_de_escena_en_nombre(nombre: str) -> int | None:
    """Número de escena que declara el nombre de archivo, o ``None``.

    Pura: no toca el sistema de archivos (``nombre`` puede ser un nombre
    inventado). Devuelve ``None`` si la extensión no es de imagen ni de video
    (:func:`es_medio_visual`), si no hay dígitos, o si el número leído es 0
    (la numeración de escenas arranca en 1, así que un ``000.png`` no
    corresponde a ninguna escena).
    """
    if not es_medio_visual(nombre):
        return None

    base = Path(nombre).stem.strip()
    sin_sufijo = _SUFIJO_DUPLICADO.match(base)
    if sin_sufijo is not None:
        base = sin_sufijo.group("base").strip()

    for patron in _PATRONES_DE_NUMERO:
        coincidencia = patron.match(base)
        if coincidencia is None:
            continue
        numero = int(coincidencia.group(1))
        return numero if numero > 0 else None

    return None


@dataclass(frozen=True)
class Emparejamiento:
    """Resultado de emparejar escenas con archivos de imagen.

    El emparejamiento y los problemas van **separados** a propósito: así el
    caller puede renderizar el 99,5% que sí está y al mismo tiempo mostrar el
    aviso de lo que falta, en vez de tener que elegir entre una cosa o la otra.
    """

    por_escena: dict[int, Path] = field(default_factory=dict)
    escenas_sin_imagen: list[int] = field(default_factory=list)
    imagenes_sin_escena: list[Path] = field(default_factory=list)
    imagenes_duplicadas: dict[int, list[Path]] = field(default_factory=dict)


def emparejar_por_numero(escenas: Sequence[Escena], archivos: Iterable[Path]) -> Emparejamiento:
    """Empareja cada escena con la imagen de **su número**, nunca por posición.

    Args:
        escenas: Las escenas del proyecto (se usa solo ``numero``).
        archivos: Rutas candidatas. Las que no tienen extensión de imagen se
            filtran y no se reportan.

    Returns:
        El :class:`Emparejamiento`, siempre: que falten imágenes es el
        escenario normal del usuario, no un error (D6). Faltantes, sobrantes y
        duplicadas se loguean como ``warning`` —un campo del resultado se
        puede ignorar, un log no— pero nunca levantan excepción.

    Si dos archivos reclaman el mismo número, gana el primero en
    :func:`orden_natural` y el resto va a ``imagenes_duplicadas``. Elegir
    determinísticamente importa más que elegir bien: el resultado tiene que ser
    el mismo en corridas sucesivas.
    """
    candidatos = sorted(
        (archivo for archivo in archivos if es_medio_visual(archivo.name)),
        key=lambda archivo: orden_natural(archivo.name),
    )
    numeros_de_escena = {escena.numero for escena in escenas}

    por_escena: dict[int, Path] = {}
    duplicadas: dict[int, list[Path]] = {}
    sin_escena: list[Path] = []

    for archivo in candidatos:
        numero = numero_de_escena_en_nombre(archivo.name)
        if numero is None or numero not in numeros_de_escena:
            sin_escena.append(archivo)
            continue
        if numero in por_escena:
            duplicadas.setdefault(numero, []).append(archivo)
            continue
        por_escena[numero] = archivo

    sin_imagen = sorted(numero for numero in numeros_de_escena if numero not in por_escena)
    emparejamiento = Emparejamiento(
        por_escena=por_escena,
        escenas_sin_imagen=sin_imagen,
        imagenes_sin_escena=sin_escena,
        imagenes_duplicadas={numero: duplicadas[numero] for numero in sorted(duplicadas)},
    )
    _avisar_de_los_problemas(emparejamiento)
    return emparejamiento


def _avisar_de_los_problemas(emparejamiento: Emparejamiento) -> None:
    """Loguea un ``warning`` por cada categoría de problema no vacía (D6)."""
    if emparejamiento.escenas_sin_imagen:
        logger.warning(
            "Faltan imágenes para %s escena(s): %s.",
            len(emparejamiento.escenas_sin_imagen),
            ", ".join(str(numero) for numero in emparejamiento.escenas_sin_imagen),
        )
    for archivo in emparejamiento.imagenes_sin_escena:
        logger.warning(
            "La imagen «%s» no corresponde a ninguna escena (número leído: %s).",
            archivo.name,
            numero_de_escena_en_nombre(archivo.name),
        )
    for numero, repetidas in emparejamiento.imagenes_duplicadas.items():
        logger.warning(
            "La escena %s tiene más de una imagen; se usa «%s» y se ignoran: %s.",
            numero,
            emparejamiento.por_escena[numero].name,
            ", ".join(archivo.name for archivo in repetidas),
        )


def listar_imagenes(carpeta: Path) -> list[Path]:
    """Lista las imágenes y clips de video de ``carpeta``, en orden natural.

    Es la **única** función de este módulo que toca el sistema de archivos, y
    está separada del emparejamiento justamente para que el emparejamiento se
    pueda testear con nombres inventados. Una carpeta inexistente devuelve
    ``[]``, no una excepción.
    """
    carpeta = Path(carpeta)
    if not carpeta.is_dir():
        return []
    archivos = [
        archivo
        for archivo in carpeta.iterdir()
        if archivo.is_file() and es_medio_visual(archivo.name)
    ]
    return sorted(archivos, key=lambda archivo: orden_natural(archivo.name))


def repartir_proporcional(cantidad_de_escenas: int, imagenes: Sequence[Path]) -> list[list[Path]]:
    """Reparte ``imagenes`` entre las escenas **proporcionalmente** (modo del boceto).

    AVISO: esta función arrastra el desfase del boceto. Con **menos** imágenes
    que escenas, cada escena recibe ``imagenes[i * n_img // n_escenas]``, así
    que una sola imagen faltante corre la asignación de todas las que siguen.
    **Ninguna ruta de Kota la llama**, ni como default ni como fallback ante
    imágenes faltantes: un fallback automático reintroduciría exactamente el
    bug que :func:`emparejar_por_numero` arregla, escondido detrás de una
    recuperación que parece prolija.

    Sobrevive porque tiene un caso de uso legítimo que el emparejamiento por
    número no cubre: "tengo 500 imágenes sueltas sin numerar y 100 escenas,
    repartilas parejo". Ahí no hay desfase posible, porque no hay una
    correspondencia 1:1 esperada que romper. La única forma de usarla es
    llamarla por su nombre (D7).
    """
    asignacion: list[list[Path]] = [[] for _ in range(cantidad_de_escenas)]
    cantidad_de_imagenes = len(imagenes)
    if not cantidad_de_escenas or not cantidad_de_imagenes:
        return asignacion

    if cantidad_de_imagenes >= cantidad_de_escenas:
        for posicion, imagen in enumerate(imagenes):
            asignacion[posicion * cantidad_de_escenas // cantidad_de_imagenes].append(imagen)
    else:
        for indice in range(cantidad_de_escenas):
            asignacion[indice].append(
                imagenes[indice * cantidad_de_imagenes // cantidad_de_escenas]
            )
    return asignacion
