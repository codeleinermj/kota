"""Escritura atómica de JSON y lectura con errores tipados.

Decisión de diseño (change ``core-proyecto-y-esquema``, D7 en la propuesta)
------------------------------------------------------------------------------
:func:`escribir_json_atomico` porta el patrón del boceto
(``tmp`` + reemplazo) con dos mejoras: ``flush()`` + ``os.fsync()`` antes del
reemplazo (si no, un corte de luz puede dejar un archivo de tamaño correcto
pero contenido vacío) y limpieza del temporal en ``finally`` si algo falla.
El temporal se escribe **en la misma carpeta** que el destino porque
``os.replace`` solo es atómico dentro del mismo volumen. Se usa
``os.replace`` (no ``Path.replace``) para dejar explícito que la atomicidad
la da el sistema operativo, no una abstracción de ``pathlib``.

Cualquier ``OSError`` se convierte en ``ErrorDeSistema`` (``escritura_fallida``
o ``lectura_fallida``): el detalle técnico queda encadenado en ``__cause__``,
nunca se propaga crudo.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from kota.core.errores import ErrorDeSistema, ErrorDeUsuario


def escribir_json_atomico(ruta: Path, datos: Any) -> None:
    """Escribe ``datos`` como JSON en ``ruta`` de forma atómica.

    Escribe primero a un temporal oculto (``.{nombre}.tmp``) en la misma
    carpeta que ``ruta``, sincroniza a disco y recién entonces reemplaza el
    destino. Si algo falla, el temporal se limpia y ``ruta`` queda intacta
    (nunca se toca hasta el ``os.replace`` final).

    Levanta:
        ErrorDeSistema: con ``codigo="escritura_fallida"`` ante cualquier
            ``OSError`` (permisos, disco lleno, etc.).
    """
    ruta = Path(ruta)
    temporal = ruta.with_name(f".{ruta.name}.tmp")
    try:
        with temporal.open("w", encoding="utf-8") as archivo:
            json.dump(datos, archivo, ensure_ascii=False, indent=2)
            archivo.flush()
            os.fsync(archivo.fileno())
        os.replace(temporal, ruta)
    except OSError as excepcion_original:
        raise ErrorDeSistema(
            "No se pudo guardar el archivo.",
            codigo="escritura_fallida",
        ) from excepcion_original
    finally:
        temporal.unlink(missing_ok=True)


def leer_json(ruta: Path) -> Any:
    """Lee y parsea JSON desde ``ruta``, con errores tipados.

    Levanta:
        ErrorDeSistema: con ``codigo="lectura_fallida"`` si el archivo no se
            puede leer (no existe, permisos, etc. — cualquier ``OSError``).
        ErrorDeUsuario: con ``codigo="json_invalido"`` si el contenido no es
            JSON válido (archivo corrupto o editado a mano).
    """
    ruta = Path(ruta)
    try:
        contenido = ruta.read_text(encoding="utf-8")
    except OSError as excepcion_original:
        raise ErrorDeSistema(
            "No se pudo leer el archivo.",
            codigo="lectura_fallida",
        ) from excepcion_original

    try:
        return json.loads(contenido)
    except json.JSONDecodeError as excepcion_original:
        raise ErrorDeUsuario(
            "El archivo contiene JSON inválido.",
            codigo="json_invalido",
        ) from excepcion_original
