"""Formato de un preset de estilo (change ``estilos-como-presets``, Fase 3).

Qué es un preset (decisión 2.A de ``PLAN.md``)
--------------------------------------------------------------------------------
"Los estilos de edición son datos, no código": un preset declara qué estilo de
imagen pedirle al generador, a qué ritmo dividir el guion, y qué movimiento,
subtítulos, sonidos, transiciones y "boil" usar — con cuánta variación. El
motor (:mod:`kota.estilos.interprete`) es quien lee estos datos y produce los
parámetros concretos que ya consumen :mod:`kota.core.guion` y
:mod:`kota.core.render`.

Por qué Pydantic-en-código y no un archivo YAML/JSON externo (por ahora)
--------------------------------------------------------------------------------
La forma más simple hoy de un catálogo de dos presets es una clase Python:
mismo patrón que :class:`~kota.core.esquema.Proyecto` (Pydantic, validación y
autocompletado gratis, sin parser ni esquema externo que mantener a mano) y
sin la superficie nueva de leer/validar archivos de usuario que no hace falta
todavía —los dos presets iniciales los define Kota, no el usuario—. El costo
de esta decisión es reversible: si más adelante hace falta que alguien edite
un preset sin tocar Python, ``Preset`` ya es un ``BaseModel`` y
``model_dump()``/``model_validate()`` alcanzan para exportar/importar JSON sin
cambiar el formato interno. Se difiere a propósito (Fase 4 de ``PLAN.md``
apunta a "un preset nuevo creado sin tocar código Python").

Campos "placeholder" (``movimiento``, ``subtitulos``, ``sonidos``,
``transiciones``, ``boil``)
--------------------------------------------------------------------------------
Este change define la **forma** del preset, no todos sus efectos: los changes
siguientes (``doodle-movimiento``, ``doodle-textura-y-subtitulos``, sonidos,
transiciones) todavía no existen. Para que agregar cada uno sea barato — y
para no inventar hoy un esquema que va a cambiar en cada uno de esos changes —
estos campos son ``dict | None`` sin validar su forma interna acá: quien
conoce (y valida) las claves de cada uno es
:mod:`kota.estilos.interprete`, que crece un campo a la vez a medida que cada
efecto se implementa. ``None`` (el default de todos) es el "no-op" que hace
que un preset sin ninguno de estos campos produzca exactamente el
comportamiento actual del motor.

Único campo con efecto real hoy: ``movimiento``, y solo con
``{"tipo": "zoom_suave"}`` (el único modo que existe, ver
:mod:`kota.core.render`); cualquier otro ``tipo`` lo rechaza el intérprete,
no este modelo.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, field_validator

from kota.core.errores import ErrorDeUsuario

_MAXIMO_SEGUNDOS_POR_IMAGEN = 60.0
"""Mismo tope que :data:`kota.core.esquema.Proyecto.segundos_por_imagen`: un
preset no debería poder pedir un ritmo que ``Proyecto`` mismo rechazaría al
guardar la división. No se importa la validación de ``esquema.py`` porque es
una función privada de ese módulo (un preset no es un proyecto), pero el
número es deliberadamente el mismo."""


def _validar_texto_no_vacio(valor: object, *, campo: str) -> str:
    """Valida que ``valor`` sea un texto no vacío después de ``strip()``.

    Compartida por ``id``, ``nombre`` y ``estilo_de_imagen``: los tres son
    texto libre que, vacío, produciría un preset inservible (un id que no se
    puede buscar, un nombre en blanco en la UI, un estilo de imagen que arma
    un pedido sin instrucción de estilo).
    """
    if not isinstance(valor, str) or not valor.strip():
        raise ErrorDeUsuario(
            f"El campo «{campo}» del preset no puede estar vacío.",
            codigo="preset_campo_invalido",
        )
    return valor


class Preset(BaseModel):
    """Un estilo de edición declarativo: qué pedir y a qué ritmo, con
    placeholders para los efectos que todavía no existen (ver el docstring
    del módulo).

    Atributos:
        id: Identificador estable (p. ej. ``"stickman-doodle"``), la clave
            que usa el catálogo (:mod:`kota.estilos.catalogo`) y la que
            guardaría un :class:`~kota.core.esquema.Proyecto` si este change
            llegara a persistir "qué preset usa cada proyecto" (no lo hace
            todavía: ver el docstring de :mod:`kota.estilos.catalogo`).
        nombre: Texto para mostrar en la UI (distinto de ``id``, que es
            estable y no se traduce).
        estilo_de_imagen: El fragmento de estilo en inglés que
            :func:`kota.core.pedido.texto_del_pedido` pega al final de cada
            prompt (lo que antes tipeaba el usuario a mano). Reemplaza al
            ``dict`` ``ESTILOS`` hardcodeado del boceto
            (``videofacil/motor/estilos.py``): acá cada preset trae el suyo.
        segundos_por_imagen: Ritmo por defecto de este estilo — reemplaza el
            valor fijo que antes se pasaba a mano a
            :func:`kota.core.guion.dividir_guion`. Rango ``(0, 60]``, igual
            que :attr:`kota.core.esquema.Proyecto.segundos_por_imagen`.
        movimiento: Placeholder de ``doodle-movimiento`` (tipo de movimiento
            e intensidad). ``None`` usa el modo por defecto del motor (zoom
            suave con las constantes actuales de
            :mod:`kota.core.render`); el único ``dict`` soportado hoy es
            ``{"tipo": "zoom_suave", ...}`` — lo valida
            :mod:`kota.estilos.interprete`, no este modelo.
        subtitulos: Placeholder de ``doodle-textura-y-subtitulos`` (estilo de
            fuente, color de la palabra clave). Sin efecto todavía.
        sonidos: Placeholder de un change futuro de sonidos. Sin efecto
            todavía.
        transiciones: Placeholder de ``doodle-transiciones``. Sin efecto
            todavía.
        boil: Placeholder del efecto "boil" (temblor de trazo). Sin efecto
            todavía.
        semilla_base: Semilla para la variación determinística de los
            efectos con azar (ver :attr:`kota.core.plan_de_render.PlanDeRender.semilla`,
            que hoy tampoco se usa en ningún cálculo). Se guarda desde ahora
            por el mismo motivo que ``PlanDeRender.semilla``: agregarla
            después obligaría a cambiar la firma de todo lo que arma un
            preset.
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    nombre: str
    estilo_de_imagen: str
    segundos_por_imagen: float
    movimiento: dict | None = None
    subtitulos: dict | None = None
    sonidos: dict | None = None
    transiciones: dict | None = None
    boil: dict | None = None
    semilla_base: int = 0

    @field_validator("id", mode="before")
    @classmethod
    def _validar_campo_id(cls, valor: object) -> str:
        return _validar_texto_no_vacio(valor, campo="id")

    @field_validator("nombre", mode="before")
    @classmethod
    def _validar_campo_nombre(cls, valor: object) -> str:
        return _validar_texto_no_vacio(valor, campo="nombre")

    @field_validator("estilo_de_imagen", mode="before")
    @classmethod
    def _validar_campo_estilo_de_imagen(cls, valor: object) -> str:
        return _validar_texto_no_vacio(valor, campo="estilo_de_imagen")

    @field_validator("segundos_por_imagen", mode="before")
    @classmethod
    def _validar_campo_segundos_por_imagen(cls, valor: object) -> float:
        if isinstance(valor, bool) or not isinstance(valor, int | float):
            raise ErrorDeUsuario(
                "Los segundos por imagen del preset tienen que ser un número "
                "mayor que 0 y hasta 60.",
                codigo="preset_campo_invalido",
            )
        numero = float(valor)
        if not 0 < numero <= _MAXIMO_SEGUNDOS_POR_IMAGEN:
            raise ErrorDeUsuario(
                "Los segundos por imagen del preset tienen que ser un número "
                "mayor que 0 y hasta 60.",
                codigo="preset_campo_invalido",
            )
        return numero
