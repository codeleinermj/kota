"""Ciclo de vida de un proyecto de Kota: crear, cargar, guardar, listar.

Decisión de diseño (change ``core-proyecto-y-esquema``, D5/D6 en la propuesta)
--------------------------------------------------------------------------------
Una carpeta por proyecto (id de 8 hex) con un ``proyecto.json`` adentro —el
modelo del boceto, que es correcto: transparente, sin base de datos,
inspeccionable a mano. Lo nuevo acá es que la carpeta vive bajo
:func:`kota.core.rutas.carpeta_de_proyectos` (nunca al lado del código), la
escritura es atómica (:mod:`kota.core.archivos`) y la carga migra esquemas
viejos con backup previo, nunca sobreescrito (:mod:`kota.core.esquema`).

:func:`listar` reutiliza :func:`cargar` para cada carpeta encontrada: así la
migración-con-backup se aplica también a proyectos viejos que aparecen en un
listado, y cualquier ``KotaError`` (id inválido, JSON corrupto, migración
imposible) se atrapa en un solo lugar para omitir esa carpeta con un warning,
sin fallar el listado completo.
"""

from __future__ import annotations

import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path

from kota.core.archivos import escribir_json_atomico, leer_json
from kota.core.errores import ErrorDeSistema, ErrorDeUsuario, KotaError
from kota.core.esquema import SCHEMA_VERSION, Proyecto, migrar, validar_id
from kota.core.registro import obtener_logger
from kota.core.rutas import carpeta_de_proyectos

logger = obtener_logger(__name__)

_NOMBRE_ARCHIVO = "proyecto.json"
_SUBCARPETAS = ("imagenes", "audio", "salida")
_MAX_INTENTOS_ID = 10


def carpeta_de_proyecto(id_proyecto: str) -> Path:
    """Carpeta del proyecto ``id_proyecto``. Valida el id antes de construir la ruta."""
    id_valido = validar_id(id_proyecto)
    return carpeta_de_proyectos() / id_valido


def crear(nombre: str) -> Proyecto:
    """Crea un proyecto nuevo: genera id, crea sus carpetas y escribe el JSON inicial.

    Reintenta con un id nuevo si la carpeta generada ya existe
    (``mkdir(exist_ok=False)``): 8 hex son 4.300 millones de combinaciones,
    una colisión es despreciable pero no imposible.
    """
    for _ in range(_MAX_INTENTOS_ID):
        id_proyecto = uuid.uuid4().hex[:8]
        carpeta = carpeta_de_proyectos() / id_proyecto
        try:
            carpeta.mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            continue
        break
    else:
        raise ErrorDeSistema(
            "No se pudo generar un id de proyecto único.",
            codigo="id_de_proyecto_no_generado",
        )

    for subcarpeta in _SUBCARPETAS:
        (carpeta / subcarpeta).mkdir(parents=True, exist_ok=True)

    proyecto = Proyecto(
        schema_version=SCHEMA_VERSION,
        id=id_proyecto,
        nombre=nombre,
        creado=datetime.now(UTC),
    )
    guardar(proyecto)
    return proyecto


def guardar(proyecto: Proyecto) -> None:
    """Escribe ``proyecto`` en su carpeta, de forma atómica."""
    carpeta = carpeta_de_proyecto(proyecto.id)
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / _NOMBRE_ARCHIVO
    escribir_json_atomico(ruta, proyecto.model_dump(mode="json"))


def cargar(id_proyecto: str) -> Proyecto:
    """Carga el proyecto ``id_proyecto``, migrando el esquema si hace falta.

    Si ``schema_version`` está desactualizada, hace un backup del JSON
    original (``proyecto.v{n}.bak``) **antes** de escribir el migrado; nunca
    sobreescribe un backup ya existente para esa versión.

    Levanta:
        ErrorDeUsuario: con ``codigo="proyecto_inexistente"`` si no hay un
            ``proyecto.json`` para ``id_proyecto``.
    """
    carpeta = carpeta_de_proyecto(id_proyecto)
    ruta = carpeta / _NOMBRE_ARCHIVO
    if not ruta.exists():
        raise ErrorDeUsuario(
            f"El proyecto «{id_proyecto}» no existe.",
            codigo="proyecto_inexistente",
        )

    datos = leer_json(ruta)
    version_original = datos.get("schema_version")

    if version_original == SCHEMA_VERSION:
        return Proyecto(**datos)

    datos_migrados = migrar(datos)

    respaldo = carpeta / f"proyecto.v{version_original}.bak"
    if respaldo.exists():
        logger.warning(
            "Ya existe un backup %s de la versión %s; se conserva sin tocar.",
            respaldo,
            version_original,
        )
    else:
        shutil.copyfile(ruta, respaldo)

    proyecto = Proyecto(**datos_migrados)
    guardar(proyecto)
    return proyecto


def listar() -> list[Proyecto]:
    """Lista los proyectos válidos, ordenados por ``creado`` descendente.

    Si la raíz de proyectos no existe, devuelve ``[]``. Las carpetas con un
    id inválido, un JSON corrupto o un esquema que no se puede migrar se
    omiten (con un warning logueado), sin fallar la operación completa.
    """
    raiz = carpeta_de_proyectos()
    if not raiz.exists():
        return []

    proyectos: list[Proyecto] = []
    for carpeta in sorted(raiz.iterdir()):
        if not carpeta.is_dir():
            continue
        try:
            proyecto = cargar(carpeta.name)
        except KotaError as error:
            logger.warning("Se omite el proyecto en %s: %s", carpeta, error)
            continue
        proyectos.append(proyecto)

    proyectos.sort(key=lambda proyecto: proyecto.creado, reverse=True)
    return proyectos
