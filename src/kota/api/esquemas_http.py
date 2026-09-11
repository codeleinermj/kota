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
