"""Intérprete de presets: :class:`~kota.estilos.preset.Preset` -> parámetros
concretos que ya consumen :mod:`kota.core.render` y :mod:`kota.core.pedido`.

Qué hace y qué no hace este módulo
--------------------------------------------------------------------------------
"El motor es un intérprete de presets" (``PLAN.md``, 2.A). Acá vive esa
lectura: dado un :class:`Preset`, produce los valores concretos —hoy,
solo los de movimiento (zoom/pop/cadencia/sacudida) y ritmo— sin que
:mod:`kota.core.render` ni :mod:`kota.core.guion` tengan que saber qué es un
preset. No interpreta ``subtitulos``, ``sonidos``, ``transiciones`` ni
``boil`` todavía porque esos campos son placeholders sin efecto (ver el
docstring de :mod:`kota.estilos.preset`): agregar su interpretación es una
función más acá cuando el change correspondiente los implemente, no un
rediseño de esta.

``render.py`` migrado (change ``doodle-movimiento``)
--------------------------------------------------------------------------------
``estilos-como-presets`` dejó ``render.py`` sin tocar a propósito, hasta saber
la forma completa de "movimiento" (ver el historial de este docstring en ese
change). Ahora que se sabe, :func:`aplicar_preset_a_ajustes_de_render`
devuelve un :class:`AjustesDeRender` cuyo :attr:`AjustesDeRender.movimiento` es
directamente un :class:`~kota.core.render.AjustesDeMovimiento` — el tipo que
ya acepta :func:`~kota.core.render.renderizar_toma`/
:func:`~kota.core.render.renderizar` —, así que conectar un preset al render
real es tan simple como
``render.renderizar(..., ajustes_de_movimiento=ajustes.movimiento)``.

Alcance de **este** change (``doodle-movimiento``): solo el puente
``Preset -> AjustesDeMovimiento``. Elegir qué preset usa cada proyecto seguía
sin existir —eso quedó para ``conectar-presets``, que agregó
``Proyecto.preset_id`` (con migración) y lo conectó en
:mod:`kota.api.trabajos`: si ``preset_id`` está seteado, carga el preset del
catálogo y le pasa ``aplicar_preset_a_ajustes_de_render(preset).movimiento``
a ``renderizar()`` como ``ajustes_de_movimiento``; si es ``None`` (el
default), sigue llamando a ``renderizar()`` sin ese parámetro — "zoom suave",
el comportamiento de siempre. ``kota.cli`` (modo carpeta local) todavía no lo
tiene: ver la nota de alcance en ``kota.cli.renderizar_carpeta``.

``AjustesDeRender`` es un ``dataclass`` y no un ``dict`` (mismo criterio que
:mod:`kota.core.plan_de_render`, ver su docstring "Por qué ``dataclass`` y no
Pydantic"): es 100% derivado de un ``Preset`` ya validado, así que no hay
nada más que validar acá, y un ``dataclass`` le da atributos con nombre
(``ajustes.movimiento.zoom_maximo``) en vez de claves de ``dict`` sin
verificar en el punto de uso.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from kota.core.esquema import Escena
from kota.core.pedido import FORMATO_POR_DEFECTO, texto_del_pedido
from kota.core.render import ZOOM_INCREMENTO_POR_CUADRO, ZOOM_MAXIMO, AjustesDeMovimiento
from kota.estilos.preset import Preset


@dataclass(frozen=True)
class AjustesDeRender:
    """Parámetros concretos de un preset, listos para pasarle a
    ``guion.py``/``render.py`` (ver el docstring del módulo).

    Atributos:
        segundos_por_imagen: Ver :attr:`Preset.segundos_por_imagen`.
        movimiento: Listo para pasarle a
            :func:`kota.core.render.renderizar` como
            ``ajustes_de_movimiento``.
    """

    segundos_por_imagen: float
    movimiento: AjustesDeMovimiento


def aplicar_preset_a_ajustes_de_render(preset: Preset) -> AjustesDeRender:
    """Interpreta ``preset.movimiento`` (y ``segundos_por_imagen``) en :class:`AjustesDeRender`.

    ``preset.movimiento is None`` (el default no-op) produce exactamente las
    constantes actuales de :mod:`kota.core.render`
    (:data:`~kota.core.render.ZOOM_INCREMENTO_POR_CUADRO`,
    :data:`~kota.core.render.ZOOM_MAXIMO`, modo
    :data:`~kota.core.render.MODO_ZOOM_SUAVE`, los tres flags de doodle en
    ``False``): es la garantía de que un preset "vacío" no cambia el render de
    hoy. Con un :class:`~kota.estilos.preset.ConfiguracionDeMovimiento` real,
    ``zoom_maximo``/``incremento_por_cuadro`` (si están, son overrides
    puntuales; ``None`` cae en la constante de :mod:`kota.core.render`) y los
    tres flags de doodle (``pop_activado``, ``cadencia_a_dos``,
    ``sacudida_en_enfasis``) pasan directo.

    No valida ``modo``: :class:`~kota.estilos.preset.ConfiguracionDeMovimiento`
    ya lo hace al construirse (``ErrorDeUsuario`` con
    ``codigo="tipo_de_movimiento_no_soportado"``), así que si esta función
    recibe un ``preset`` ya es porque su ``movimiento`` es válido.
    """
    config = preset.movimiento
    if config is None:
        movimiento = AjustesDeMovimiento()
    else:
        movimiento = AjustesDeMovimiento(
            modo=config.modo,
            zoom_incremento_por_cuadro=(
                config.incremento_por_cuadro
                if config.incremento_por_cuadro is not None
                else ZOOM_INCREMENTO_POR_CUADRO
            ),
            zoom_maximo=config.zoom_maximo if config.zoom_maximo is not None else ZOOM_MAXIMO,
            pop_activado=config.pop_activado,
            cadencia_a_dos=config.cadencia_a_dos,
            sacudida_en_enfasis=config.sacudida_en_enfasis,
        )

    return AjustesDeRender(segundos_por_imagen=preset.segundos_por_imagen, movimiento=movimiento)


def texto_del_pedido_con_preset(
    escenas: Sequence[Escena], preset: Preset, *, formato: str = FORMATO_POR_DEFECTO
) -> str:
    """Arma el pedido de prompts usando ``preset.estilo_de_imagen`` en vez de
    un estilo tipeado a mano.

    Por qué esta función vive acá y no en :mod:`kota.core.pedido`
    --------------------------------------------------------------------------------
    ``tests/test_pedido.py`` fija por código las dependencias permitidas de
    ``pedido.py`` (``esquema``, ``errores``, ``registro`` — ver también
    ``tests/test_import_smoke.py::DEPENDENCIAS_PERMITIDAS``) precisamente para
    que ese módulo no conozca ningún catálogo de estilos (Requisito 6 de
    ``core-guion-y-escenas``: "el estilo entra por parámetro; el catálogo es
    otro change"). Importar :class:`Preset` ahí invertiría la dirección de
    dependencia que el resto del núcleo respeta (la flecha va de las capas de
    arriba hacia ``core``, nunca al revés — mismo principio que ya aplica
    ``kota.providers`` con ``kota.core``). Esta función no le agrega nada a
    ``texto_del_pedido``: solo le pasa ``estilo=preset.estilo_de_imagen``, así
    que vivir en ``kota.estilos`` (que sí puede importar ``kota.core``) le
    alcanza sin tocar la firma ni los imports de ``pedido.py``.

    El modo "estilo libre" (el usuario tipea el suyo) sigue disponible sin
    cambios: es simplemente llamar a
    :func:`kota.core.pedido.texto_del_pedido` directo con el ``estilo`` que
    el usuario haya escrito, como ya hacían ``cli.py`` y ``api/app.py``.
    """
    return texto_del_pedido(escenas, estilo=preset.estilo_de_imagen, formato=formato)
