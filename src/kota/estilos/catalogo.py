"""Catálogo de presets: un único estilo de edición ("doodle").

Un solo preset, a propósito (change ``pulir-metodo-de-edicion``)
--------------------------------------------------------------------------------
El catálogo tenía antes dos presets, ``stickman-doodle`` y ``doodle-amarillo``,
que en los hechos **editaban exactamente igual**: compartían el mismo
``movimiento`` (:data:`_MOVIMIENTO_DOODLE`), los mismos ``subtitulos``,
``textura`` y ``sonidos`` — literalmente los mismos objetos de Python,
repetidos dos veces en el ``dict``. Lo único que los distinguía
(``estilo_de_imagen``, un texto de sugerencia para el pedido de prompts, y
``segundos_por_imagen``) no llegaba a afectar ningún render real: ninguno de
los dos campos lo usaba ni ``api/app.py`` ni ``api/trabajos.py`` ni
``cli.py`` (ver el docstring de :mod:`kota.estilos.interprete`, sección
"removidos"). Dos opciones en la UI que producen el mismo video es peor que
una sola: el usuario elige entre dos nombres sin ninguna diferencia real que
pueda notar.

Se fusionan en uno: :data:`ID_DOODLE`. El plan es seguir afinando este único
preset con el tiempo (más adelante, posiblemente transiciones horneadas,
más variedad de SFX, etc. — ver ``PLAN.md``) en vez de mantener dos catálogos
en paralelo que habría que actualizar los dos a la vez cada vez.

Sonidos: apagado (change ``apagar-pop``, plan de pulido post primera prueba real)
--------------------------------------------------------------------------------
El SFX de "pop" sintético (change ``doodle-sonidos``) estuvo activado hasta
que el usuario probó Kota de punta a punta por primera vez y lo describió
como un "pitido" molesto — el tono ``sine`` puro no se sintió como un pop
orgánico. Se apaga (``_SONIDOS_DOODLE`` vuelve al default
``pop_activado=False``) y **no queda planificado un rediseño**: se retoma
solo si el usuario lo pide explícitamente más adelante. El mecanismo de
mezcla de :mod:`kota.core.sonidos`/``render.mezclar_audio`` no se toca —
sigue andando y probado, simplemente no se usa desde el preset hoy. El pop
**visual** (``_MOVIMIENTO_DOODLE.pop_activado``, la entrada con rebote) es un
efecto distinto y no tuvo ninguna queja — sigue activado.

Movimiento: ``pop_y_zoom`` con todo activado (change ``doodle-movimiento``)
--------------------------------------------------------------------------------
Los tres efectos de ``doodle-movimiento`` (pop con rebote, cadencia a dos,
sacudida en énfasis) son "el look doodle hecho a mano" que describe
``PLAN.md``. El preset activa
:attr:`~kota.estilos.preset.ConfiguracionDeMovimiento.pop_activado`,
:attr:`~kota.estilos.preset.ConfiguracionDeMovimiento.cadencia_a_dos` y
:attr:`~kota.estilos.preset.ConfiguracionDeMovimiento.sacudida_en_enfasis` sin
overridear ``zoom_maximo``/``incremento_por_cuadro`` (quedan en las constantes
de :mod:`kota.core.render`).

Ojo: esto es un modo **distinto** del "zoom suave que alterna dirección"
(``zoom-alternado-y-continuo``) que ya se usa sin ningún preset elegido —
"edición por defecto" y "Doodle" se ven distinto a propósito, para poder
compararlos con el mismo video y decidir cuál conviene pulir.

Por qué un ``dict`` de módulo y no, por ejemplo, leer de un directorio de
archivos
--------------------------------------------------------------------------------
Mismo argumento que en :mod:`kota.estilos.preset`: con dos presets fijos que
define Kota (no el usuario), un ``dict`` a nivel de módulo es lo más simple
que funciona y lo más fácil de leer para revisar los datos exactos que
contiene. Si más adelante el catálogo crece o necesita presets definidos por
el usuario, :func:`listar_presets`/:func:`obtener_preset` ya son la interfaz
estable detrás de la que se puede cambiar el almacenamiento sin tocar a
quien los llama.

Qué **no** hacía este módulo hasta ``conectar-presets``: no persistía "qué
preset eligió cada proyecto" — :class:`~kota.core.esquema.Proyecto` no tenía
``preset_id``. Ese wiring (``preset_id`` en el esquema con su migración,
``POST /api/proyectos/<id>/preset``/``GET /api/estilos`` en
:mod:`kota.api.app`, y :mod:`kota.api.trabajos` aplicando
:func:`~kota.estilos.interprete.aplicar_preset_a_ajustes_de_render` antes de
llamar a :func:`kota.core.render.renderizar`) ya existe: ver el docstring de
:attr:`kota.core.esquema.Proyecto.preset_id`.
"""

from __future__ import annotations

from kota.core.errores import ErrorDeUsuario
from kota.core.render import MODO_POP_Y_ZOOM
from kota.estilos.preset import (
    ConfiguracionDeMovimiento,
    ConfiguracionDeSonido,
    ConfiguracionDeSubtitulos,
    ConfiguracionDeTextura,
    Preset,
)

ID_DOODLE = "doodle"

_MOVIMIENTO_DOODLE = ConfiguracionDeMovimiento(
    modo=MODO_POP_Y_ZOOM,
    pop_activado=True,
    cadencia_a_dos=True,
    sacudida_en_enfasis=True,
)
"""Movimiento del preset doodle (ver "Movimiento..." en el docstring del
módulo): los tres efectos de ``doodle-movimiento`` activados, sin overrides
de ritmo de zoom."""

_SUBTITULOS_DOODLE = ConfiguracionDeSubtitulos(
    fuente_manuscrita=True,
    resaltar_palabra_clave=True,
)
"""Subtítulos del preset doodle (change ``doodle-textura-y-subtitulos``):
fuente manuscrita vendorizada + palabra clave en rojo — el patrón de
``PLAN.md`` ("el rojo es el color de alarma en 4 de 5 referencias")."""

_TEXTURA_DOODLE = ConfiguracionDeTextura(activada=True)
"""Textura del preset doodle: activada con la intensidad por defecto
(:data:`~kota.core.render.NOISE_ALLS_POR_DEFECTO`, ya elegida como "sutil,
legible" — ver su docstring)."""

_SONIDOS_DOODLE = ConfiguracionDeSonido(pop_activado=False)
"""Sonidos del preset doodle: apagado (change ``apagar-pop`` — ver "Sonidos:
apagado" en el docstring del módulo). El pop visual sigue activo en
``_MOVIMIENTO_DOODLE``; solo se apagó el sonido."""

_PRESETS: dict[str, Preset] = {
    ID_DOODLE: Preset(
        id=ID_DOODLE,
        nombre="Doodle",
        movimiento=_MOVIMIENTO_DOODLE,
        subtitulos=_SUBTITULOS_DOODLE,
        textura=_TEXTURA_DOODLE,
        sonidos=_SONIDOS_DOODLE,
    ),
}


def listar_presets() -> list[Preset]:
    """Los presets del catálogo, en el orden en que se declararon."""
    return list(_PRESETS.values())


def obtener_preset(id_preset: str) -> Preset:
    """El preset con ``id == id_preset``.

    Levanta:
        ErrorDeUsuario: con ``codigo="preset_no_encontrado"`` si no existe
            —mismo criterio que el resto del dominio (ver
            :mod:`kota.core.errores`): elegir un preset que no está es algo
            que quien llama puede corregir, no una falla del sistema.
    """
    preset = _PRESETS.get(id_preset)
    if preset is None:
        raise ErrorDeUsuario(
            f"No existe el preset «{id_preset}».",
            codigo="preset_no_encontrado",
        )
    return preset
