"""Intérprete de presets: :class:`~kota.estilos.preset.Preset` -> parámetros
concretos que ya consumen :mod:`kota.core.render` y :mod:`kota.core.pedido`.

Qué hace y qué no hace este módulo
--------------------------------------------------------------------------------
"El motor es un intérprete de presets" (``PLAN.md``, 2.A). Acá vive esa
lectura: dado un :class:`Preset`, produce los valores concretos —movimiento
(zoom/pop/cadencia/sacudida), ritmo, subtítulos, textura y, desde
``doodle-sonidos``, el SFX de pop— sin que :mod:`kota.core.render` ni
:mod:`kota.core.guion` tengan que saber qué es un preset. No interpreta
``transiciones`` ni ``boil`` todavía porque esos campos son placeholders sin
efecto (ver el docstring de :mod:`kota.estilos.preset`): agregar su
interpretación es una función más acá cuando el change correspondiente los
implemente, no un rediseño de esta.

Sonidos (change ``doodle-sonidos``)
--------------------------------------------------------------------------------
Mismo patrón que ``movimiento``/``subtitulos``/``textura``:
:func:`aplicar_preset_a_ajustes_de_render` agrega ``sonido``
(:class:`~kota.core.render.AjustesDeSonido`) a :class:`AjustesDeRender`,
traduciendo :class:`~kota.estilos.preset.ConfiguracionDeSonido` 1:1
(``pop_activado`` pasa directo; el WAV en sí y la carpeta donde cachearlo no
son decisión del preset, ver :mod:`kota.core.sonidos` y el ``carpeta_de_sonidos``
de :func:`kota.core.render.renderizar`). :mod:`kota.api.trabajos` conecta
``sonido`` igual que ya conecta ``movimiento``/``subtitulos``/``textura``.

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

Subtítulos y textura (change ``doodle-textura-y-subtitulos``)
--------------------------------------------------------------------------------
Mismo patrón que ``movimiento``: :func:`aplicar_preset_a_ajustes_de_render`
agrega ``subtitulos`` (:class:`~kota.core.render.AjustesDeSubtitulos`) y
``textura`` (:class:`~kota.core.render.AjustesDeTextura`) a
:class:`AjustesDeRender`, interpretando
:class:`~kota.estilos.preset.ConfiguracionDeSubtitulos`/
:class:`~kota.estilos.preset.ConfiguracionDeTextura`. La única traducción que
no es 1:1 es ``fuente_manuscrita``: además de elegir el nombre de fuente
(:data:`~kota.core.subtitulos_ass.FUENTE_MANUSCRITA` vs.
:data:`~kota.core.subtitulos_ass.FUENTE_POR_DEFECTO`), tiene que setear
:attr:`~kota.core.render.AjustesDeSubtitulos.carpeta_de_fuentes` a
:data:`~kota.core.subtitulos_ass.CARPETA_DE_FUENTES_VENDORIZADAS` — sin eso
``libass`` no encuentra la fuente vendorizada (ver el gotcha real en
:mod:`kota.core.render`, sección "``fontsdir`` del filtro ``ass=``"). Con
``fuente_manuscrita=False`` (el default), ``carpeta_de_fuentes`` queda en
``None`` a propósito: la fuente del sistema no necesita ``fontsdir``.
:mod:`kota.api.trabajos` conecta los dos igual que ya conecta ``movimiento``.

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
from kota.core.render import (
    ZOOM_INCREMENTO_POR_CUADRO,
    ZOOM_MAXIMO,
    AjustesDeMovimiento,
    AjustesDeSonido,
    AjustesDeSubtitulos,
    AjustesDeTextura,
)
from kota.core.subtitulos_ass import (
    CARPETA_DE_FUENTES_VENDORIZADAS,
    COLOR_ASS_ROJO,
    FUENTE_MANUSCRITA,
    FUENTE_POR_DEFECTO,
)
from kota.estilos.preset import (
    ConfiguracionDeSonido,
    ConfiguracionDeSubtitulos,
    ConfiguracionDeTextura,
    Preset,
)


@dataclass(frozen=True)
class AjustesDeRender:
    """Parámetros concretos de un preset, listos para pasarle a
    ``guion.py``/``render.py`` (ver el docstring del módulo).

    Atributos:
        segundos_por_imagen: Ver :attr:`Preset.segundos_por_imagen`.
        movimiento: Listo para pasarle a
            :func:`kota.core.render.renderizar` como
            ``ajustes_de_movimiento``.
        subtitulos: Listo para pasarle como ``ajustes_de_subtitulos`` (change
            ``doodle-textura-y-subtitulos``).
        textura: Listo para pasarle como ``ajustes_de_textura`` (change
            ``doodle-textura-y-subtitulos``).
        sonido: Listo para pasarle como ``ajustes_de_sonido`` (change
            ``doodle-sonidos``).
    """

    segundos_por_imagen: float
    movimiento: AjustesDeMovimiento
    subtitulos: AjustesDeSubtitulos
    textura: AjustesDeTextura
    sonido: AjustesDeSonido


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

    return AjustesDeRender(
        segundos_por_imagen=preset.segundos_por_imagen,
        movimiento=movimiento,
        subtitulos=_ajustes_de_subtitulos(preset.subtitulos),
        textura=_ajustes_de_textura(preset.textura),
        sonido=_ajustes_de_sonido(preset.sonidos),
    )


def _ajustes_de_subtitulos(config: ConfiguracionDeSubtitulos | None) -> AjustesDeSubtitulos:
    """Interpreta ``preset.subtitulos`` en :class:`~kota.core.render.AjustesDeSubtitulos`.

    ``config is None`` (el default no-op) produce
    :class:`~kota.core.render.AjustesDeSubtitulos` con sus propios defaults:
    fuente del sistema, sin resaltar palabra clave, sin ``fontsdir`` — el
    ``.ass`` de siempre. Ver "Subtítulos y textura" en el docstring del
    módulo para por qué ``fuente_manuscrita`` setea también
    ``carpeta_de_fuentes``.
    """
    if config is None:
        return AjustesDeSubtitulos()
    return AjustesDeSubtitulos(
        fuente=FUENTE_MANUSCRITA if config.fuente_manuscrita else FUENTE_POR_DEFECTO,
        color_de_palabra_clave=COLOR_ASS_ROJO if config.resaltar_palabra_clave else None,
        carpeta_de_fuentes=CARPETA_DE_FUENTES_VENDORIZADAS if config.fuente_manuscrita else None,
    )


def _ajustes_de_textura(config: ConfiguracionDeTextura | None) -> AjustesDeTextura:
    """Interpreta ``preset.textura`` en :class:`~kota.core.render.AjustesDeTextura`.

    ``config is None`` (el default no-op) produce
    :class:`~kota.core.render.AjustesDeTextura` con sus propios defaults:
    ``activada=False``, sin ningún filtro agregado.
    """
    if config is None:
        return AjustesDeTextura()
    return AjustesDeTextura(
        activada=config.activada,
        intensidad_de_ruido=config.intensidad_de_ruido,
    )


def _ajustes_de_sonido(config: ConfiguracionDeSonido | None) -> AjustesDeSonido:
    """Interpreta ``preset.sonidos`` en :class:`~kota.core.render.AjustesDeSonido`.

    ``config is None`` (el default no-op) produce
    :class:`~kota.core.render.AjustesDeSonido` con sus propios defaults:
    ``pop_activado=False``, sin ningún SFX mezclado.
    """
    if config is None:
        return AjustesDeSonido()
    return AjustesDeSonido(pop_activado=config.pop_activado)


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
