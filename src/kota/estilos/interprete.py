"""Intérprete de presets: :class:`~kota.estilos.preset.Preset` -> parámetros
concretos que ya consumen :mod:`kota.core.render` y :mod:`kota.core.pedido`.

Qué hace y qué no hace este módulo
--------------------------------------------------------------------------------
"El motor es un intérprete de presets" (``PLAN.md``, 2.A). Acá vive esa
lectura: dado un :class:`Preset`, produce los valores concretos —hoy,
solo los de movimiento (zoom) y ritmo— sin que :mod:`kota.core.render` ni
:mod:`kota.core.guion` tengan que saber qué es un preset. No interpreta
``subtitulos``, ``sonidos``, ``transiciones`` ni ``boil`` todavía porque esos
campos son placeholders sin efecto (ver el docstring de
:mod:`kota.estilos.preset`): agregar su interpretación es una función más acá
cuando el change correspondiente los implemente, no un rediseño de esta.

Decisión: ``render.py`` y ``guion.py`` **no** se migraron a leer un preset en
este change
--------------------------------------------------------------------------------
El change pide, como mínimo, definir la *forma* del preset y el intérprete —
conectar ``core-plan-de-render``/``core-ejecutor-ffmpeg`` con un preset real es
tarea explícita de ``doodle-movimiento`` (el próximo change de Fase 3, que
además agrega los modos de movimiento nuevos: pop con rebote, sacudida,
cadencia a dos). Wire-earlo ahora significaría tocar la firma de
:func:`~kota.core.render.renderizar_toma` y
:func:`~kota.core.render.renderizar` (que hoy leen
``ZOOM_INCREMENTO_POR_CUADRO``/``ZOOM_MAXIMO`` como constantes de módulo, no
como parámetros) sin ganar nada usable todavía —seguiría existiendo un solo
modo de movimiento, "zoom_suave"—, y volver a tocar esas firmas en
``doodle-movimiento`` para agregar los modos nuevos. Mejor una migración de
``render.py`` cuando ya se sabe la forma completa que necesita (varios modos
de movimiento), no dos migraciones parciales. :func:`aplicar_preset_a_ajustes_de_render`
ya deja listos los valores que esa migración va a necesitar, así que el costo
de "no migrar ahora" es bajo.

``AjustesDeRender`` es un ``dataclass`` y no un ``dict`` (mismo criterio que
:mod:`kota.core.plan_de_render`, ver su docstring "Por qué ``dataclass`` y no
Pydantic"): es 100% derivado de un ``Preset`` ya validado, así que no hay
nada más que validar acá, y un ``dataclass`` le da atributos con nombre
(``ajustes.zoom_maximo``) en vez de claves de ``dict`` sin verificar en el
punto de uso.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from kota.core.errores import ErrorDeUsuario
from kota.core.esquema import Escena
from kota.core.pedido import FORMATO_POR_DEFECTO, texto_del_pedido
from kota.core.render import ZOOM_INCREMENTO_POR_CUADRO, ZOOM_MAXIMO
from kota.estilos.preset import Preset

TIPO_DE_MOVIMIENTO_ZOOM_SUAVE = "zoom_suave"
"""Único ``movimiento["tipo"]`` soportado hoy: el mismo modo fijo que ya
implementa :mod:`kota.core.render`. Los modos nuevos (pop, sacudida, cadencia
a dos) son de ``doodle-movimiento``."""


@dataclass(frozen=True)
class AjustesDeRender:
    """Parámetros concretos de un preset, listos para pasarle a
    ``guion.py``/``render.py`` cuando ese wiring exista (ver el docstring del
    módulo).

    Atributos:
        segundos_por_imagen: Ver :attr:`Preset.segundos_por_imagen`.
        zoom_incremento_por_cuadro: Equivalente a
            :data:`kota.core.render.ZOOM_INCREMENTO_POR_CUADRO`.
        zoom_maximo: Equivalente a :data:`kota.core.render.ZOOM_MAXIMO`.
    """

    segundos_por_imagen: float
    zoom_incremento_por_cuadro: float
    zoom_maximo: float


def aplicar_preset_a_ajustes_de_render(preset: Preset) -> AjustesDeRender:
    """Interpreta ``preset.movimiento`` (y ``segundos_por_imagen``) en :class:`AjustesDeRender`.

    ``preset.movimiento is None`` (el default no-op) produce exactamente las
    constantes actuales de :mod:`kota.core.render`
    (:data:`~kota.core.render.ZOOM_INCREMENTO_POR_CUADRO`,
    :data:`~kota.core.render.ZOOM_MAXIMO`): es la garantía de que un preset
    "vacío" no cambia el render de hoy. Un ``movimiento`` con
    ``{"tipo": "zoom_suave"}`` puede además sobreescribir
    ``incremento_por_cuadro`` y/o ``zoom_maximo`` puntualmente; las claves
    ausentes también caen en la constante de :mod:`kota.core.render`.

    Levanta:
        ErrorDeUsuario: con ``codigo="tipo_de_movimiento_no_soportado"`` si
            ``preset.movimiento["tipo"]`` no es
            :data:`TIPO_DE_MOVIMIENTO_ZOOM_SUAVE`. Los modos nuevos llegan
            con ``doodle-movimiento``.
    """
    movimiento = preset.movimiento or {}
    tipo = movimiento.get("tipo", TIPO_DE_MOVIMIENTO_ZOOM_SUAVE)
    if tipo != TIPO_DE_MOVIMIENTO_ZOOM_SUAVE:
        raise ErrorDeUsuario(
            f"El preset «{preset.id}» pide un movimiento de tipo «{tipo}», que "
            "todavía no está soportado (por ahora solo existe «zoom_suave»).",
            codigo="tipo_de_movimiento_no_soportado",
        )

    return AjustesDeRender(
        segundos_por_imagen=preset.segundos_por_imagen,
        zoom_incremento_por_cuadro=movimiento.get(
            "incremento_por_cuadro", ZOOM_INCREMENTO_POR_CUADRO
        ),
        zoom_maximo=movimiento.get("zoom_maximo", ZOOM_MAXIMO),
    )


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
