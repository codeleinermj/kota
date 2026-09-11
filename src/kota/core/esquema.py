"""Esquema versionado de proyecto (v1) y mecanismo de migración registrada.

Decisión de diseño (change ``core-proyecto-y-esquema``, D3-D6 en la propuesta)
--------------------------------------------------------------------------------
``Proyecto`` es un ``pydantic.BaseModel`` con ``extra="forbid"``: un campo
desconocido es un error, no algo a ignorar en silencio. Es seguro porque
existe el guard de versión futura (:func:`migrar`): un JSON de una Kota más
nueva se rechaza por ``schema_version`` antes de que Pydantic se queje de un
campo que no conoce.

Validación del id (``[0-9a-f]{8}``, D6): es la barrera contra path traversal
heredada del boceto. :func:`validar_id` levanta ``ErrorDeUsuario`` — no
``ValueError`` ni ``AssertionError`` — a propósito: Pydantic v2 solo atrapa
``ValueError``/``TypeError``/``AssertionError`` dentro de un validador y los
envuelve en un ``ValidationError`` genérico; cualquier otra excepción se
propaga tal cual. Usar ``ErrorDeUsuario`` (que no es ninguna de esas tres)
hace que construir ``Proyecto(id=<inválido>, ...)`` levante *directamente*
``ErrorDeUsuario(codigo="id_de_proyecto_invalido")``, en vez de un
``ValidationError`` de Pydantic que un caller tendría que desempacar. El
validador corre en modo ``before`` para interceptar el valor crudo (incluido
``None`` o un tipo que no sea ``str``) antes de que Pydantic intente
coercionarlo.

Migración (D5): :func:`migrar` lee ``datos["schema_version"]`` y aplica en
cadena las funciones registradas con :func:`registrar_migracion` (una por
versión de *origen*) hasta ``version_objetivo`` (por defecto,
``SCHEMA_VERSION``). Cada migración recibe y devuelve un ``dict`` crudo,
nunca un modelo — el modelo siempre representa la versión *actual*, así que
expresar una migración en términos de él se rompería en cuanto el modelo
volviera a cambiar. ``migrar()`` acepta un registro y una versión objetivo
inyectables para que los tests ejerciten el mecanismo real sin mutar el
registro global del proceso.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime

from pydantic import BaseModel, ConfigDict, field_validator

from kota.core.errores import ErrorDeSistema, ErrorDeUsuario

SCHEMA_VERSION = 1

_PATRON_ID = re.compile(r"[0-9a-f]{8}")

Migracion = Callable[[dict], dict]
RegistroDeMigraciones = dict[int, Migracion]

_MIGRACIONES: RegistroDeMigraciones = {}


def registrar_migracion(*, desde: int) -> Callable[[Migracion], Migracion]:
    """Registra, en el registro global del proceso, una migración ``dict -> dict``.

    ``desde`` es la versión de origen que la función sabe migrar (a la
    siguiente versión en la cadena). Para tests, usar el parámetro
    ``migraciones=`` de :func:`migrar` en vez de mutar este registro global.
    """

    def decorador(funcion: Migracion) -> Migracion:
        _MIGRACIONES[desde] = funcion
        return funcion

    return decorador


def validar_id(id_proyecto: object) -> str:
    """Valida que ``id_proyecto`` matchee exactamente ``[0-9a-f]{8}``.

    Acepta cualquier tipo (no solo ``str``): un id que no sea ``str`` (por
    ejemplo ``None``) también es inválido. Nunca construye ninguna ruta.

    Levanta:
        ErrorDeUsuario: con ``codigo="id_de_proyecto_invalido"`` si no
            matchea (incluye ``None``, vacío, longitud incorrecta,
            mayúsculas, caracteres no hexadecimales o intentos de path
            traversal como ``"../etc"``).
    """
    if not isinstance(id_proyecto, str) or not _PATRON_ID.fullmatch(id_proyecto):
        raise ErrorDeUsuario(
            "El identificador del proyecto no es válido.",
            codigo="id_de_proyecto_invalido",
        )
    return id_proyecto


def _validar_nombre(nombre: object) -> str:
    """Valida que ``nombre`` sea un texto no vacío después de ``strip()``."""
    if not isinstance(nombre, str) or not nombre.strip():
        raise ErrorDeUsuario(
            "El nombre del proyecto no puede estar vacío.",
            codigo="nombre_de_proyecto_invalido",
        )
    return nombre


class Proyecto(BaseModel):
    """Esquema v1 del proyecto: el esqueleto mínimo (D4 en la propuesta).

    v1 no asume que es la forma final — asume que hay migración. Campos de
    dominio (``guion``, ``escenas``, ``imagenes``, ...) llegan en changes
    posteriores como ``schema_version`` 2 en adelante.
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: int
    id: str
    nombre: str
    creado: datetime

    @field_validator("id", mode="before")
    @classmethod
    def _validar_campo_id(cls, valor: object) -> str:
        return validar_id(valor)

    @field_validator("nombre", mode="before")
    @classmethod
    def _validar_campo_nombre(cls, valor: object) -> str:
        return _validar_nombre(valor)


def migrar(
    datos: dict,
    *,
    migraciones: RegistroDeMigraciones | None = None,
    version_objetivo: int | None = None,
) -> dict:
    """Migra ``datos`` (dict crudo) hasta ``version_objetivo``.

    No muta ``datos``: trabaja siempre sobre una copia. Aplica en cadena las
    migraciones de ``migraciones`` (o, si no se pasa, el registro global
    poblado por :func:`registrar_migracion`) hasta alcanzar
    ``version_objetivo`` (o, si no se pasa, :data:`SCHEMA_VERSION`).

    Levanta:
        ErrorDeUsuario: con ``codigo="proyecto_de_version_futura"`` si
            ``datos["schema_version"]`` es mayor que el objetivo — es
            accionable ("actualizá Kota").
        ErrorDeSistema: con ``codigo="migracion_faltante"`` si una versión
            vieja no tiene migración registrada, o con
            ``codigo="migracion_sin_avance"`` si una migración registrada no
            sube la versión (evita un bucle infinito). Ambos son huecos del
            código, no algo que el usuario pueda resolver.
    """
    registro = migraciones if migraciones is not None else _MIGRACIONES
    objetivo = version_objetivo if version_objetivo is not None else SCHEMA_VERSION

    resultado = dict(datos)
    version_actual = resultado.get("schema_version")

    if not isinstance(version_actual, int):
        raise ErrorDeSistema(
            "El proyecto no tiene una versión de esquema reconocible.",
            codigo="migracion_faltante",
        )

    if version_actual > objetivo:
        raise ErrorDeUsuario(
            "Este proyecto fue creado con una versión más nueva de Kota. Actualizá Kota.",
            codigo="proyecto_de_version_futura",
        )

    while version_actual < objetivo:
        migracion = registro.get(version_actual)
        if migracion is None:
            raise ErrorDeSistema(
                f"Falta la migración de proyectos desde la versión {version_actual}.",
                codigo="migracion_faltante",
            )

        resultado = migracion(resultado)
        nueva_version = resultado.get("schema_version")
        if not isinstance(nueva_version, int) or nueva_version <= version_actual:
            raise ErrorDeSistema(
                f"La migración desde la versión {version_actual} no avanzó la versión del esquema.",
                codigo="migracion_sin_avance",
            )
        version_actual = nueva_version

    return resultado
