"""Modelos Pydantic de validación de los cuerpos JSON que llegan por HTTP.

Decisión de diseño (change ``api-http-y-validacion``)
--------------------------------------------------------------------------------
Cada ruta que recibe JSON valida el cuerpo con uno de estos modelos **antes**
de tocar :mod:`kota.core`: un campo faltante o de un tipo incorrecto se
rechaza acá, con un 400 claro, en vez de llegar al núcleo y fallar de una
forma menos predecible. Esto es justamente lo que el boceto
(``videofacil/app.py``) no hacía: leía el body con
``request.get_json(force=True)`` sin ningún modelo, así que por ejemplo un
``segundos_por_imagen`` mandado como texto llegaba crudo hasta la lógica de
dominio.

``extra="forbid"`` en los dos modelos, mismo criterio que ``Proyecto`` en
:mod:`kota.core.esquema`: un campo desconocido en el body es un error del
cliente, no algo para ignorar en silencio.

Estos modelos validan **forma** (tipos, presencia), no reglas de negocio: que
``nombre`` no sea un string vacío o que ``segundos_por_imagen`` esté en rango
lo sigue validando :mod:`kota.core.esquema` cuando el proyecto se construye o
se actualiza — duplicar esa regla acá crearía dos fuentes de verdad que
podrían desalinearse.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from kota.core.esquema import SEGUNDOS_POR_IMAGEN_POR_DEFECTO


class CrearProyectoRequest(BaseModel):
    """Cuerpo de ``POST /api/proyectos``."""

    model_config = ConfigDict(extra="forbid")

    nombre: str


class GuardarGuionRequest(BaseModel):
    """Cuerpo de ``POST /api/proyectos/<id>/guion``."""

    model_config = ConfigDict(extra="forbid")

    texto: str
    segundos_por_imagen: float = SEGUNDOS_POR_IMAGEN_POR_DEFECTO


class CrearRenderRequest(BaseModel):
    """Cuerpo (opcional) de ``POST /api/proyectos/<id>/crear``.

    Todos los campos son opcionales con default ``None`` porque este endpoint
    también se puede llamar sin body: "renderizá con lo que ya tiene el
    proyecto". Qué valores de ``voz`` son válidos (``edge``/``azure``/``falso``)
    es una regla del dominio (:data:`kota.cli.VOCES_DISPONIBLES`), no de forma,
    así que se valida en la ruta y no acá — mismo criterio que el resto de
    este módulo (ver el docstring del módulo).
    """

    model_config = ConfigDict(extra="forbid")

    voz: str | None = None
    fps: int | None = None
    ancho: int | None = None
    alto: int | None = None


class ReordenarImagenesRequest(BaseModel):
    """Cuerpo de ``POST /api/proyectos/<id>/imagenes/orden``.

    Change ``reordenar-imagenes-drag-and-drop``.

    ``orden`` es la lista de nombres de archivo **ya existentes** en la
    carpeta de imágenes del proyecto, en el orden final deseado (posición 0
    → escena 1, posición 1 → escena 2, ...). Que cada nombre exista de
    verdad y no se escape de la carpeta es una regla de negocio/seguridad,
    no de forma — se valida en la ruta (mismo criterio que ``preset_id``).
    """

    model_config = ConfigDict(extra="forbid")

    orden: list[str]


class EstablecerVozRequest(BaseModel):
    """Cuerpo de ``POST /api/proyectos/<id>/voz`` (change ``proyecto-voz-id-v4``).

    A diferencia de :class:`EstablecerPresetRequest`, la ruta que consume
    esto NO valida ``voz_id`` contra el catálogo (ver el docstring de
    ``Proyecto.voz_id``): es texto libre para el proveedor, a propósito, para
    no bloquear el guardado si el catálogo nunca se pudo poblar.
    """

    model_config = ConfigDict(extra="forbid")

    voz_id: str


class EstablecerPresetRequest(BaseModel):
    """Cuerpo de ``POST /api/proyectos/<id>/preset`` (change ``conectar-presets``).

    Valida solo forma (que venga un ``preset_id`` de tipo texto): que ese id
    exista de verdad en el catálogo es una regla de negocio, no de forma, así
    que se valida en la ruta con :func:`kota.estilos.catalogo.obtener_preset`
    — mismo criterio que ``voz`` en :class:`CrearRenderRequest`.
    """

    model_config = ConfigDict(extra="forbid")

    preset_id: str
