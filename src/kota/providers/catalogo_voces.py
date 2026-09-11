"""Catálogo de voces disponibles (change ``catalogo-de-voces-edge``, plan de pulido).

Por qué un catálogo compartido para edge-tts y Azure
--------------------------------------------------------------------------------
edge-tts y Azure Speech usan el **mismo** motor de voces neuronales de
Microsoft — mismos ids (``es-AR-TomasNeural`` existe en los dos, ya
verificado al construir ``voz-azure-f0``). No son catálogos distintos: es la
misma lista servida por dos puertas de acceso (una gratis y sin clave, la
otra oficial y con la clave del usuario). Por eso este módulo expone
**un solo** catálogo, sacado de ``edge_tts.voices.list_voices()`` —la única
de las dos que se puede consultar sin ninguna clave configurada— y ese mismo
catálogo sirve para elegir voz sin importar con cuál de los dos proveedores
termine sintetizando el render.

Caché en disco, no en memoria del proceso
--------------------------------------------------------------------------------
``list_voices()`` es una llamada de red a un endpoint de Microsoft no
publicado oficialmente para este uso (mismo tipo de fragilidad que ya tiene
documentada :mod:`kota.providers.edge_tts`) y devuelve cientos de voces — no
tiene sentido pagarla en cada carga de la página. Se cachea en disco, bajo
:func:`kota.core.rutas.archivo_de_cache_de_voces`, con un campo
``obtenido_en`` propio para el TTL (:data:`TTL_SEGUNDOS`, 7 días) — no se usa
el ``mtime`` del archivo, más explícito y testeable sin tocar el filesystem
del sistema.

El refresco es **bajo demanda**, no en un hilo de fondo: la primera consulta
después de vencido el TTL dispara ``list_voices()`` y esa request paga el
costo; no hay justificación para la complejidad de un hilo periódico en una
app de escritorio de un solo usuario.

Resiliencia: si el refresco falla (sin red, el endpoint cambió), **se sirve
la caché vieja** si existe, con un ``warning`` en el log — no se rompe la
ruta que expone esto. Si nunca hubo caché y el refresco falla (instalación
nueva sin red), se devuelve una lista vacía, también sin excepción: el
selector de voz en la UI tiene que poder degradar a un campo de texto libre
en vez de bloquear el flujo entero (:func:`kota.providers.edge_tts` ya
acepta cualquier id de voz como texto libre).
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from typing import Any

from kota.core.archivos import escribir_json_atomico
from kota.core.registro import obtener_logger
from kota.core.rutas import archivo_de_cache_de_voces

logger = obtener_logger(__name__)

TTL_SEGUNDOS = 7 * 24 * 3600
"""Cuánto se considera vigente la caché antes de volver a pegarle a la red.
Una semana: el catálogo de voces de Microsoft no cambia seguido, y el costo
de un refresco de más (unos segundos de red) es mucho más barato que el de
uno de menos (voces nuevas tardan una semana en aparecer)."""


@dataclass(frozen=True)
class VozDisponible:
    """Una voz del catálogo, con lo mínimo que necesita un selector en la UI."""

    id: str
    locale: str
    nombre: str
    genero: str


def _importar_edge_tts() -> Any | None:
    """Import perezoso de ``edge_tts``, o ``None`` si no está instalado.

    A diferencia de :func:`kota.providers.edge_tts._importar_edge_tts`, acá
    la ausencia de la librería **no** es un ``ErrorDeUsuario`` accionable:
    sintetizar voz sin la librería no tiene alternativa, pero *listar* el
    catálogo sí la tiene (la caché vieja, o una lista vacía) — ver el
    docstring del módulo, sección "Resiliencia".
    """
    try:
        import edge_tts
    except ImportError:
        return None
    return edge_tts


def _refrescar_desde_la_red() -> list[dict[str, Any]] | None:
    """Pega a ``list_voices()``; ``None`` ante cualquier fallo (sin distinguir cuál)."""
    modulo = _importar_edge_tts()
    if modulo is None:
        return None
    try:
        return asyncio.run(modulo.voices.list_voices())
    except Exception:  # noqa: BLE001 - cualquier fallo de red/librería es "no se pudo refrescar"
        logger.warning("No se pudo refrescar el catálogo de voces desde la red.", exc_info=True)
        return None


def _leer_cache() -> dict[str, Any] | None:
    """Contenido crudo de la caché, o ``None`` si no existe o está corrupta."""
    ruta = archivo_de_cache_de_voces()
    try:
        contenido = ruta.read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        datos = json.loads(contenido)
    except json.JSONDecodeError:
        logger.warning("La caché del catálogo de voces tiene JSON inválido; se ignora.")
        return None
    if not isinstance(datos, dict) or "voces" not in datos or "obtenido_en" not in datos:
        return None
    return datos


def _cache_vigente(cache: dict[str, Any]) -> bool:
    return (time.time() - cache["obtenido_en"]) < TTL_SEGUNDOS


def _parsear(crudo: list[dict[str, Any]]) -> list[VozDisponible]:
    """Convierte la respuesta cruda de ``list_voices()`` a :class:`VozDisponible`.

    Filtra silenciosamente las entradas sin ``ShortName``/``Locale`` (no
    debería pasar con la librería real, pero una caché vieja de una versión
    distinta de ``edge-tts`` no tiene por qué tener exactamente esta forma).
    """
    voces = [
        VozDisponible(
            id=voz["ShortName"],
            locale=voz["Locale"],
            nombre=voz.get("FriendlyName", voz["ShortName"]),
            genero=voz.get("Gender", ""),
        )
        for voz in crudo
        if "ShortName" in voz and "Locale" in voz
    ]
    return sorted(voces, key=lambda voz: (voz.locale, voz.id))


def obtener_catalogo(*, forzar_refresco: bool = False) -> list[VozDisponible]:
    """El catálogo de voces, cacheado en disco (ver el docstring del módulo).

    Args:
        forzar_refresco: ignora el TTL y pega a la red igual, aunque la
            caché todavía esté vigente. Pensado para tests y para un botón
            de "actualizar catálogo" si hiciera falta más adelante — la ruta
            HTTP de este change no lo expone todavía.
    """
    cache = _leer_cache()
    if cache is not None and not forzar_refresco and _cache_vigente(cache):
        return _parsear(cache["voces"])

    crudo = _refrescar_desde_la_red()
    if crudo is not None:
        ruta = archivo_de_cache_de_voces()
        ruta.parent.mkdir(parents=True, exist_ok=True)
        escribir_json_atomico(ruta, {"obtenido_en": time.time(), "voces": crudo})
        return _parsear(crudo)

    if cache is not None:
        logger.warning("Sirviendo el catálogo de voces cacheado (vencido): no se pudo refrescar.")
        return _parsear(cache["voces"])

    logger.warning("No hay catálogo de voces disponible (sin red y sin caché previa).")
    return []
