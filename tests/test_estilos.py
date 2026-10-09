"""Tests de `kota.estilos`: formato del preset, intérprete y catálogo doodle
(change `estilos-como-presets`, fusionado a un solo preset en
`pulir-metodo-de-edicion`).

Pocos tests a propósito (ver el pedido del change): los que anclan el
contrato real —el catálogo tiene lo que dice tener, un preset "vacío" no
cambia el comportamiento actual del motor, y los bordes de error— no los que
re-verifican lo que Pydantic ya garantiza.
"""

from __future__ import annotations

import pytest

from kota.core.errores import ErrorDeUsuario
from kota.core.render import (
    MODO_POP_Y_ZOOM,
    MODO_ZOOM_SUAVE,
    ZOOM_INCREMENTO_POR_CUADRO,
    ZOOM_MAXIMO,
)
from kota.core.subtitulos_ass import (
    CARPETA_DE_FUENTES_VENDORIZADAS,
    COLOR_ASS_ROJO,
    FUENTE_MANUSCRITA,
    FUENTE_POR_DEFECTO,
)
from kota.estilos.catalogo import ID_DOODLE, listar_presets, obtener_preset
from kota.estilos.interprete import aplicar_preset_a_ajustes_de_render
from kota.estilos.preset import (
    ConfiguracionDeMovimiento,
    ConfiguracionDeSonido,
    ConfiguracionDeSubtitulos,
    ConfiguracionDeTextura,
    Preset,
)

# --- Catálogo -----------------------------------------------------------------


def test_el_catalogo_tiene_exactamente_un_preset_doodle() -> None:
    ids = {preset.id for preset in listar_presets()}

    assert ids == {ID_DOODLE}


def test_el_preset_doodle_usa_zoom_suave_no_pop_y_zoom() -> None:
    """Change `elegir-zoom-suave`: el usuario comparó los dos modos con el
    mismo video y eligió el zoom suave (pop_y_zoom se sentía con un temblor
    constante mientras acercaba/alejaba)."""
    preset = obtener_preset(ID_DOODLE)

    assert preset.movimiento is not None
    assert preset.movimiento.modo == MODO_ZOOM_SUAVE
    assert preset.movimiento.pop_activado is False
    assert preset.movimiento.cadencia_a_dos is False
    assert preset.movimiento.sacudida_en_enfasis is False


def test_el_preset_doodle_tiene_el_sfx_de_pop_apagado() -> None:
    """Change `apagar-pop`: el usuario probó Kota y describió el SFX como un
    "pitido" molesto — se apaga, sin rediseño planificado (ver el docstring
    de `_SONIDOS_DOODLE` en `catalogo.py`)."""
    preset = obtener_preset(ID_DOODLE)

    assert preset.sonidos is not None
    assert preset.sonidos.pop_activado is False


def test_el_preset_doodle_tiene_subtitulos_manuscritos_y_textura() -> None:
    preset = obtener_preset(ID_DOODLE)

    assert preset.subtitulos is not None
    assert preset.subtitulos.fuente_manuscrita is True
    assert preset.subtitulos.resaltar_palabra_clave is True
    assert preset.textura is not None
    assert preset.textura.activada is True


def test_obtener_preset_inexistente_levanta_error_de_usuario() -> None:
    with pytest.raises(ErrorDeUsuario) as excinfo:
        obtener_preset("no-existe")

    assert excinfo.value.codigo == "preset_no_encontrado"


# --- Formato del preset (Pydantic) --------------------------------------------


def test_preset_serializa_y_deserializa_sin_perder_datos() -> None:
    original = Preset(
        id="prueba",
        nombre="De prueba",
        movimiento=ConfiguracionDeMovimiento(modo=MODO_ZOOM_SUAVE, zoom_maximo=1.3),
        semilla_base=7,
    )

    reconstruido = Preset.model_validate(original.model_dump())

    assert reconstruido == original


def test_preset_rechaza_un_campo_desconocido() -> None:
    with pytest.raises(Exception):  # noqa: B017 - ValidationError de pydantic
        Preset(id="x", nombre="X", campo_que_no_existe="sorpresa")


def test_preset_con_id_vacio_levanta_error_de_usuario() -> None:
    with pytest.raises(ErrorDeUsuario) as excinfo:
        Preset(id="  ", nombre="X")

    assert excinfo.value.codigo == "preset_campo_invalido"


# --- Intérprete: ajustes de render --------------------------------------------


def test_preset_sin_movimiento_reproduce_las_constantes_actuales_de_render() -> None:
    """El preset "no-op" (sin `movimiento`) no cambia el render de hoy."""
    preset = Preset(id="neutro", nombre="Neutro")

    ajustes = aplicar_preset_a_ajustes_de_render(preset)

    assert ajustes.movimiento.modo == MODO_ZOOM_SUAVE
    assert ajustes.movimiento.zoom_incremento_por_cuadro == ZOOM_INCREMENTO_POR_CUADRO
    assert ajustes.movimiento.zoom_maximo == ZOOM_MAXIMO
    assert ajustes.movimiento.pop_activado is False
    assert ajustes.movimiento.cadencia_a_dos is False
    assert ajustes.movimiento.sacudida_en_enfasis is False


def test_preset_con_movimiento_personalizado_sobreescribe_el_zoom() -> None:
    preset = Preset(
        id="zoom-fuerte",
        nombre="Zoom fuerte",
        movimiento=ConfiguracionDeMovimiento(
            modo=MODO_ZOOM_SUAVE, zoom_maximo=1.3, incremento_por_cuadro=0.002
        ),
    )

    ajustes = aplicar_preset_a_ajustes_de_render(preset)

    assert ajustes.movimiento.zoom_maximo == 1.3
    assert ajustes.movimiento.zoom_incremento_por_cuadro == 0.002


def test_preset_con_doodle_activado_pasa_los_tres_flags() -> None:
    preset = Preset(
        id="doodle",
        nombre="Doodle",
        movimiento=ConfiguracionDeMovimiento(
            modo=MODO_POP_Y_ZOOM,
            pop_activado=True,
            cadencia_a_dos=True,
            sacudida_en_enfasis=True,
        ),
    )

    ajustes = aplicar_preset_a_ajustes_de_render(preset)

    assert ajustes.movimiento.modo == MODO_POP_Y_ZOOM
    assert ajustes.movimiento.pop_activado is True
    assert ajustes.movimiento.cadencia_a_dos is True
    assert ajustes.movimiento.sacudida_en_enfasis is True


def test_configuracion_de_movimiento_con_modo_no_soportado_levanta_error_de_usuario() -> None:
    with pytest.raises(ErrorDeUsuario) as excinfo:
        ConfiguracionDeMovimiento(modo="sacudida")  # type: ignore[arg-type]

    assert excinfo.value.codigo == "tipo_de_movimiento_no_soportado"


# --- Intérprete: subtítulos y textura (change `doodle-textura-y-subtitulos`) --


def test_preset_sin_subtitulos_ni_textura_reproduce_el_comportamiento_actual() -> None:
    """El preset "no-op" (sin `subtitulos` ni `textura`) no cambia el render de hoy."""
    preset = Preset(id="neutro", nombre="Neutro")

    ajustes = aplicar_preset_a_ajustes_de_render(preset)

    assert ajustes.subtitulos.fuente == FUENTE_POR_DEFECTO
    assert ajustes.subtitulos.color_de_palabra_clave is None
    assert ajustes.subtitulos.carpeta_de_fuentes is None
    assert ajustes.textura.activada is False
    assert ajustes.sonido.pop_activado is False


def test_preset_con_subtitulos_manuscritos_setea_fuente_carpeta_y_color_de_clave() -> None:
    preset = Preset(
        id="doodle-subs",
        nombre="Doodle subs",
        subtitulos=ConfiguracionDeSubtitulos(fuente_manuscrita=True, resaltar_palabra_clave=True),
        textura=ConfiguracionDeTextura(activada=True, intensidad_de_ruido=12),
    )

    ajustes = aplicar_preset_a_ajustes_de_render(preset)

    assert ajustes.subtitulos.fuente == FUENTE_MANUSCRITA
    assert ajustes.subtitulos.carpeta_de_fuentes == CARPETA_DE_FUENTES_VENDORIZADAS
    assert ajustes.subtitulos.color_de_palabra_clave == COLOR_ASS_ROJO
    assert ajustes.textura.activada is True
    assert ajustes.textura.intensidad_de_ruido == 12


# --- Intérprete: sonidos (change `doodle-sonidos`) -----------------------------


def test_preset_con_sonidos_pop_activado_pasa_el_flag_a_ajustes_de_sonido() -> None:
    preset = Preset(
        id="doodle-sfx",
        nombre="Doodle SFX",
        sonidos=ConfiguracionDeSonido(pop_activado=True),
    )

    ajustes = aplicar_preset_a_ajustes_de_render(preset)

    assert ajustes.sonido.pop_activado is True
