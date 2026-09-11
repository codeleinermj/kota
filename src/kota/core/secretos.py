"""Claves de APIs del usuario: leer y guardar ``secretos.json``.

Decisión de diseño (change ``voz-azure-f0``)
--------------------------------------------------------------------------------
El archivo lo define :func:`kota.core.rutas.archivo_de_secretos` y vive en la
raíz de datos del usuario, **fuera del repositorio**: ningún ``git add .`` puede
alcanzarlo. Este módulo es la única puerta de entrada y salida a ese archivo.

Leer **nunca levanta excepción**: la respuesta a "no hay clave configurada" es
``None``, y eso incluye el archivo ausente (el caso normal la primera vez) y el
archivo corrupto (editado a mano, cortado a la mitad por un apagón). Un secreto
ilegible no es un error del sistema: es un secreto que no está, y quien llama ya
tiene que manejar ese caso igual. Por eso **no** se reusa
:func:`kota.core.archivos.leer_json`, que es lo correcto para un
``proyecto.json`` —ahí un JSON corrupto sí es un error que hay que mostrar— y
justo lo contrario de lo que se necesita acá. El caso corrupto sí deja un
``warning`` en el log, porque si el usuario cargó la clave y Kota la ignora en
silencio, el síntoma ("me pide la clave de nuevo") no apunta para nada a su
causa.

Escribir sí reusa :func:`kota.core.archivos.escribir_json_atomico`: guardar un
secreto es un ``read-modify-write`` del archivo entero, y sin atomicidad un corte
en el momento justo se lleva **todas** las claves, no solo la que se estaba
guardando.
"""

from __future__ import annotations

import json
from typing import Any

from kota.core.archivos import escribir_json_atomico
from kota.core.registro import obtener_logger
from kota.core.rutas import archivo_de_secretos

logger = obtener_logger(__name__)

_PERMISOS_SOLO_DEL_DUENO = 0o600
"""Solo el dueño lee y escribe. En Windows el SO ignora casi todo el modo."""


def _leer_todos() -> dict[str, Any]:
    """Devuelve el contenido del archivo de secretos, o ``{}`` si no se puede leer.

    Nunca levanta: archivo ausente, ilegible, JSON inválido o un JSON que no es
    un objeto se tratan todos como "no hay secretos guardados".
    """
    ruta = archivo_de_secretos()
    try:
        contenido = ruta.read_text(encoding="utf-8")
    except FileNotFoundError:
        # El caso normal la primera vez que corre Kota: no es nada raro y no
        # merece ni un warning.
        return {}
    except OSError:
        logger.warning("No se pudo leer el archivo de secretos; se asume que está vacío.")
        return {}

    try:
        datos = json.loads(contenido)
    except json.JSONDecodeError:
        logger.warning(
            "El archivo de secretos tiene JSON inválido; se ignora su contenido. "
            "Volvé a guardar tus claves para regenerarlo."
        )
        return {}

    if not isinstance(datos, dict):
        logger.warning("El archivo de secretos no contiene un objeto JSON; se ignora su contenido.")
        return {}
    return datos


def obtener_secreto(clave: str) -> str | None:
    """Devuelve el secreto guardado bajo ``clave``, o ``None`` si no hay.

    Un valor que no es un texto, o que es solo espacios, cuenta como ausente: una
    clave de API en blanco produce un 401 confuso en vez de un "configurá tu
    clave" claro. El valor se devuelve con ``strip()`` aplicado, porque una clave
    pegada desde el portal de Azure suele arrastrar un salto de línea.
    """
    valor = _leer_todos().get(clave)
    if isinstance(valor, str) and valor.strip():
        return valor.strip()
    return None


def guardar_secreto(clave: str, valor: str) -> None:
    """Guarda ``valor`` bajo ``clave``, conservando los demás secretos.

    Crea la carpeta de datos si no existe y escribe de forma atómica. Los
    permisos del archivo se restringen al dueño en cuanto el sistema operativo lo
    soporte (en Windows es casi un no-op, y no fallar ahí es a propósito:
    no poder endurecer permisos no es razón para perder la clave).

    Levanta:
        ErrorDeSistema: con ``codigo="escritura_fallida"`` si el disco o los
            permisos no permiten escribir (viene de ``escribir_json_atomico``).
    """
    secretos = _leer_todos()
    secretos[clave] = valor
    ruta = archivo_de_secretos()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    escribir_json_atomico(ruta, secretos)
    try:
        ruta.chmod(_PERMISOS_SOLO_DEL_DUENO)
    except OSError:
        logger.debug("No se pudieron restringir los permisos del archivo de secretos.")
