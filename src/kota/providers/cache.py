"""Caché de voz **por bloque de texto**, dentro de la carpeta del proyecto.

Decisión de diseño (change ``core-voz-enchufable``, D7 en la propuesta)
--------------------------------------------------------------------------------
La unidad de caché es **un bloque de texto**: el texto que se le pasó al
proveedor, sin ninguna suposición sobre de dónde salió ni cuánto abarca. Es el
corolario directo de la decisión central del change (ver
:mod:`kota.providers.base`): si la clave fuera el número de un trozo de guion,
cambiar la granularidad de síntesis invalidaría la caché entera y obligaría a
reescribir este módulo. Siendo por texto, el mismo archivo sirve a cualquier
granularidad — un bloque que aparece idéntico en dos divisiones distintas del
guion se sintetiza una sola vez, para siempre.

Por eso en todo este módulo no hay un solo nombre, parámetro ni docstring que
hable de una granularidad concreta. Es un requisito verificado por un test, no
una buena intención.

La clave es ``sha1(identificador_del_proveedor | texto)[:16]``, portada del
boceto. No es un hash de seguridad (va con ``usedforsecurity=False`` explícito
para que quede claro a quien audite): es un nombre de archivo corto, estable y
seguro para cualquier sistema de archivos, a partir de un texto de largo
arbitrario con acentos, saltos de línea y emoji. 16 hex son 64 bits; el costo de
una colisión es "un bloque suena como otro", reparable borrando la caché.

Que el ``identificador`` del proveedor entre en el hash es lo que hace que
cambiar de voz, de velocidad o de proveedor **sí** re-sintetice, sin borrar nada
a mano.

Cada entrada son dos archivos: el audio (``<clave><extensión del proveedor>``) y
sus metadatos (``<clave>.json``, con la duración y los tiempos por palabra). Los
metadatos no se pueden reconstruir del audio sin FFmpeg ni re-sintetizar, así que
sin ellos la caché ahorraría la descarga pero devolvería un resultado a medias.
El audio se escribe primero y el JSON después: si hay JSON, hay audio.

Toda la caché es contenido **derivado y descartable**. Borrar la carpeta siempre
tiene que ser seguro, y por lo tanto encontrarla a medio borrar o con un JSON
corrupto también: se loguea un ``warning`` y se vuelve a sintetizar. Nunca un
``ErrorDeUsuario`` — el usuario no editó eso, y si lo editó, arreglárselo es
gratis.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from kota.core.archivos import escribir_json_atomico, leer_json
from kota.core.errores import KotaError
from kota.core.registro import obtener_logger
from kota.core.rutas import carpeta_de_cache_de_voz
from kota.providers.base import PalabraConTiempo, ProveedorDeVoz, ResultadoSintesis, validar_texto

logger = obtener_logger(__name__)

LARGO_DE_CLAVE = 16
"""Caracteres hex de la clave (64 bits). Nombre de archivo corto y estable."""

EXTENSION_DE_METADATOS = ".json"
_SEPARADOR_DE_FIRMA = "|"


def clave_de_bloque(texto: str, identificador_del_proveedor: str) -> str:
    """Clave de caché de un bloque de texto sintetizado por un proveedor dado.

    Pura y determinista: el mismo texto con el mismo proveedor da siempre la
    misma clave, en cualquier máquina y en cualquier corrida.
    """
    firma = _SEPARADOR_DE_FIRMA.join((identificador_del_proveedor, texto))
    digest = hashlib.sha1(firma.encode("utf-8"), usedforsecurity=False)
    return digest.hexdigest()[:LARGO_DE_CLAVE]


def sintetizar_con_cache(
    proveedor: ProveedorDeVoz,
    texto: str,
    *,
    carpeta_del_proyecto: Path,
) -> ResultadoSintesis:
    """Devuelve el audio de ``texto``, sintetizándolo solo si no está cacheado.

    La carpeta de caché se resuelve con
    :func:`kota.core.rutas.carpeta_de_cache_de_voz` (vive dentro del proyecto,
    que es lo que el usuario puede borrar, copiar o mover entero) y se crea si no
    existe.

    Args:
        proveedor: Quién sintetiza. Su ``identificador`` entra en la clave, así
            que dos configuraciones distintas no se pisan.
        texto: El bloque de texto a convertir en voz.
        carpeta_del_proyecto: Carpeta raíz del proyecto (la que devuelve
            ``kota.core.proyecto.carpeta_de_proyecto``).

    Returns:
        El :class:`~kota.providers.base.ResultadoSintesis`, leído de la caché o
        recién sintetizado. En los dos casos ``ruta`` apunta al archivo cacheado.

    Levanta:
        Lo que levante el proveedor (ver :meth:`ProveedorDeVoz.sintetizar`). Un
        problema **de la caché** nunca levanta: se loguea y se re-sintetiza.
    """
    validar_texto(texto)
    carpeta = carpeta_de_cache_de_voz(Path(carpeta_del_proyecto))
    carpeta.mkdir(parents=True, exist_ok=True)

    clave = clave_de_bloque(texto, proveedor.identificador)
    audio = carpeta / f"{clave}{proveedor.extension_de_audio}"
    metadatos = carpeta / f"{clave}{EXTENSION_DE_METADATOS}"

    if audio.exists() and metadatos.exists():
        cacheado = _leer_metadatos(metadatos, audio)
        if cacheado is not None:
            logger.debug("Voz reutilizada de la caché: %s", audio)
            return cacheado

    resultado = proveedor.sintetizar(texto, audio)
    escribir_json_atomico(metadatos, _a_metadatos(resultado, texto, proveedor.identificador))
    return resultado


def _a_metadatos(resultado: ResultadoSintesis, texto: str, identificador: str) -> dict[str, Any]:
    """Arma el JSON de una entrada de caché.

    ``texto`` e ``identificador`` van en claro y **no se leen nunca**: están para
    que un humano pueda abrir la carpeta de caché y entender qué es cada hash.
    """
    palabras = resultado.palabras
    return {
        "duracion": resultado.duracion,
        "palabras": None if palabras is None else [palabra.model_dump() for palabra in palabras],
        "texto": texto,
        "identificador": identificador,
    }


def _leer_metadatos(metadatos: Path, audio: Path) -> ResultadoSintesis | None:
    """Lee una entrada de caché, o ``None`` si no sirve.

    Devuelve ``None`` (con un ``warning``) ante un JSON ilegible, corrupto, de
    forma inesperada o con valores que el modelo rechaza. El llamador
    re-sintetiza: es más barato que intentar reparar algo descartable.
    """
    try:
        datos = leer_json(metadatos)
        if not isinstance(datos, dict):
            raise ValueError("los metadatos no son un objeto JSON")
        palabras = datos.get("palabras")
        return ResultadoSintesis(
            ruta=audio,
            duracion=datos["duracion"],
            palabras=(
                None if palabras is None else [PalabraConTiempo(**palabra) for palabra in palabras]
            ),
        )
    except (KotaError, KeyError, TypeError, ValueError) as problema:
        logger.warning(
            "La caché de voz en %s no se pudo usar (%s): se vuelve a sintetizar.",
            metadatos,
            problema,
        )
        return None
