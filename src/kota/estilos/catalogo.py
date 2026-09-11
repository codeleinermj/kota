"""Catálogo de presets: los dos primeros estilos doodle de Fase 3.

Qué presets trae este change (tabla de ``PLAN.md``, sección de referencias)
--------------------------------------------------------------------------------
``estilos-como-presets`` define la forma del preset y el intérprete; los
presets concretos que incluye son los dos marcados "Alta prioridad" en
``PLAN.md``:

- ``stickman-doodle`` — "Stickman doodle sobre blanco", el primero (como el
  reel de referencia). Ritmo ~3 s por imagen.
- ``doodle-amarillo`` — "Doodle amarillo con mascota" (referencia: un canal de dibujo). ``PLAN.md`` da un rango de 3–5 s; se eligió **4** (el punto
  medio) porque no hay todavía evidencia (un spike de Fase 3) que diga si
  conviene más cerca de un extremo, y 4 no favorece ninguno de los dos sin
  motivo.

Sonidos: apagado (change ``apagar-pop``, plan de pulido post primera prueba real)
--------------------------------------------------------------------------------
El SFX de "pop" sintético (change ``doodle-sonidos``) estuvo activado en los
dos presets hasta que el usuario probó Kota de punta a punta por primera vez
y lo describió como un "pitido" molesto — el tono ``sine`` puro no se sintió
como un pop orgánico. Se apaga (``_SONIDOS_DOODLE`` vuelve al default
``pop_activado=False``) y **no queda planificado un rediseño**: se retoma
solo si el usuario lo pide explícitamente más adelante. El mecanismo de
mezcla de :mod:`kota.core.sonidos`/``render.mezclar_audio`` no se toca —
sigue andando y probado, simplemente no se usa desde ningún preset hoy. El
pop **visual** (``_MOVIMIENTO_DOODLE.pop_activado``, la entrada con rebote)
es un efecto distinto y no tuvo ninguna queja — sigue activado.

Movimiento: los dos presets usan ``pop_y_zoom`` con todo activado (change
``doodle-movimiento``)
--------------------------------------------------------------------------------
Los tres efectos de ``doodle-movimiento`` (pop con rebote, cadencia a dos,
sacudida en énfasis) son "el look doodle hecho a mano" que describe
``PLAN.md``, y estos dos son justo los presets doodle del catálogo — no tiene
sentido que un preset doodle se quede en el "zoom suave" liso. Los dos activan
:attr:`~kota.estilos.preset.ConfiguracionDeMovimiento.pop_activado`,
:attr:`~kota.estilos.preset.ConfiguracionDeMovimiento.cadencia_a_dos` y
:attr:`~kota.estilos.preset.ConfiguracionDeMovimiento.sacudida_en_enfasis` sin
overridear ``zoom_maximo``/``incremento_por_cuadro`` (quedan en las constantes
de :mod:`kota.core.render`): no hay todavía evidencia de que estos dos estilos
necesiten un ritmo de zoom distinto entre sí.

El texto de ``estilo_de_imagen`` de ambos se portó tal cual del boceto
(``videofacil/motor/estilos.py``, ``ESTILOS["stickman_doodle"]`` y
``ESTILOS["doodle_amarillo"]``): es texto ya afinado a mano contra un
generador de imágenes real, y reescribirlo "prolijo" arriesgaría perder el
matiz que lo hace funcionar. Los otros cuatro estilos del boceto
(``minimal_gris``, ``stickman_pintado``, ``webcomic``, ``cartoon_fotos``) y el
modo ``libre`` no se portan en este change: ``PLAN.md`` solo marca los dos de
arriba como prioridad alta para Fase 3; agregar el resto es barato después
—una entrada más en :data:`_PRESETS`— y agregarlos ahora sin necesidad
infla el change sin validar nada nuevo del formato.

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

ID_STICKMAN_DOODLE = "stickman-doodle"
ID_DOODLE_AMARILLO = "doodle-amarillo"

_MOVIMIENTO_DOODLE = ConfiguracionDeMovimiento(
    modo=MODO_POP_Y_ZOOM,
    pop_activado=True,
    cadencia_a_dos=True,
    sacudida_en_enfasis=True,
)
"""Movimiento de los dos presets doodle (ver "Movimiento..." en el docstring
del módulo): los tres efectos de ``doodle-movimiento`` activados, sin
overrides de ritmo de zoom."""

_SUBTITULOS_DOODLE = ConfiguracionDeSubtitulos(
    fuente_manuscrita=True,
    resaltar_palabra_clave=True,
)
"""Subtítulos de los dos presets doodle (change ``doodle-textura-y-subtitulos``):
fuente manuscrita vendorizada + palabra clave en rojo — el patrón de
``PLAN.md`` ("el rojo es el color de alarma en 4 de 5 referencias"), y el
estilo manuscrito que describen las dos referencias doodle del catálogo."""

_TEXTURA_DOODLE = ConfiguracionDeTextura(activada=True)
"""Textura de los dos presets doodle: activada con la intensidad por defecto
(:data:`~kota.core.render.NOISE_ALLS_POR_DEFECTO`, ya elegida como "sutil,
legible" — ver su docstring). Ninguno de los dos presets pide un valor
distinto: no hay todavía evidencia de que necesiten intensidades diferentes
entre sí."""

_SONIDOS_DOODLE = ConfiguracionDeSonido(pop_activado=False)
"""Sonidos de los dos presets doodle: apagado (change ``apagar-pop`` — ver
"Sonidos: apagado" en el docstring del módulo). El pop visual sigue activo
en ``_MOVIMIENTO_DOODLE``; solo se apagó el sonido."""

_PRESETS: dict[str, Preset] = {
    ID_STICKMAN_DOODLE: Preset(
        id=ID_STICKMAN_DOODLE,
        nombre="Stickman doodle sobre blanco",
        estilo_de_imagen=(
            "simple hand-drawn doodle illustration, a cute stick figure character with a big "
            "round white head, dot eyes and thin black line limbs, flat pastel colors, clean "
            "plain white background, educational explainer style"
        ),
        segundos_por_imagen=3.0,
        movimiento=_MOVIMIENTO_DOODLE,
        subtitulos=_SUBTITULOS_DOODLE,
        textura=_TEXTURA_DOODLE,
        sonidos=_SONIDOS_DOODLE,
    ),
    ID_DOODLE_AMARILLO: Preset(
        id=ID_DOODLE_AMARILLO,
        nombre="Doodle amarillo con mascota",
        estilo_de_imagen=(
            "hand-drawn doodle illustration, thin black ink outlines, flat muted colors, plain "
            "mustard-yellow background, lots of empty space, a cute kid mascot with curly "
            "orange hair and freckles on the left side, small hand-lettered uppercase labels "
            "in Spanish"
        ),
        segundos_por_imagen=4.0,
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
