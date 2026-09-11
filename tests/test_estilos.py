"""Tests de `kota.estilos`: formato del preset, intérprete y catálogo doodle
(change `estilos-como-presets`).

Pocos tests a propósito (ver el pedido del change): los que anclan el
contrato real —el catálogo tiene lo que dice tener, un preset "vacío" no
cambia el comportamiento actual del motor, y los bordes de error— no los que
re-verifican lo que Pydantic ya garantiza.
"""

from __future__ import annotations

import pytest

from kota.core.errores import ErrorDeUsuario
from kota.core.esquema import Escena
from kota.core.render import ZOOM_INCREMENTO_POR_CUADRO, ZOOM_MAXIMO
from kota.estilos.catalogo import (
    ID_DOODLE_AMARILLO,
    ID_STICKMAN_DOODLE,
    listar_presets,
    obtener_preset,
)
from kota.estilos.interprete import (
    aplicar_preset_a_ajustes_de_render,
    texto_del_pedido_con_preset,
)
from kota.estilos.preset import Preset

# --- Catálogo -----------------------------------------------------------------


def test_el_catalogo_tiene_exactamente_los_dos_presets_esperados() -> None:
    ids = {preset.id for preset in listar_presets()}

    assert ids == {ID_STICKMAN_DOODLE, ID_DOODLE_AMARILLO}


def test_stickman_doodle_tiene_estilo_de_imagen_y_ritmo_de_3_segundos() -> None:
    preset = obtener_preset(ID_STICKMAN_DOODLE)

    assert preset.estilo_de_imagen.strip() != ""
    assert "stick figure" in preset.estilo_de_imagen
    assert preset.segundos_por_imagen == 3.0


def test_doodle_amarillo_tiene_estilo_de_imagen_y_ritmo_en_3_5() -> None:
    preset = obtener_preset(ID_DOODLE_AMARILLO)

    assert preset.estilo_de_imagen.strip() != ""
    assert "mustard-yellow" in preset.estilo_de_imagen
    assert 3.0 <= preset.segundos_por_imagen <= 5.0


def test_obtener_preset_inexistente_levanta_error_de_usuario() -> None:
    with pytest.raises(ErrorDeUsuario) as excinfo:
        obtener_preset("no-existe")

    assert excinfo.value.codigo == "preset_no_encontrado"


# --- Formato del preset (Pydantic) --------------------------------------------


def test_preset_serializa_y_deserializa_sin_perder_datos() -> None:
    original = Preset(
        id="prueba",
        nombre="De prueba",
        estilo_de_imagen="flat cartoon",
        segundos_por_imagen=2.5,
        movimiento={"tipo": "zoom_suave", "zoom_maximo": 1.3},
        semilla_base=7,
    )

    reconstruido = Preset.model_validate(original.model_dump())

    assert reconstruido == original


def test_preset_rechaza_un_campo_desconocido() -> None:
    with pytest.raises(Exception):  # noqa: B017 - ValidationError de pydantic
        Preset(
            id="x",
            nombre="X",
            estilo_de_imagen="flat cartoon",
            segundos_por_imagen=3.0,
            campo_que_no_existe="sorpresa",
        )


def test_preset_con_id_vacio_levanta_error_de_usuario() -> None:
    with pytest.raises(ErrorDeUsuario) as excinfo:
        Preset(id="  ", nombre="X", estilo_de_imagen="flat cartoon", segundos_por_imagen=3.0)

    assert excinfo.value.codigo == "preset_campo_invalido"


# --- Intérprete: pedido de prompts --------------------------------------------


def test_texto_del_pedido_con_preset_usa_el_estilo_de_imagen_del_preset() -> None:
    preset = obtener_preset(ID_STICKMAN_DOODLE)
    escenas = [Escena(numero=1, texto="Una escena.")]

    texto = texto_del_pedido_con_preset(escenas, preset)

    assert preset.estilo_de_imagen in texto


# --- Intérprete: ajustes de render --------------------------------------------


def test_preset_sin_movimiento_reproduce_las_constantes_actuales_de_render() -> None:
    """El preset "no-op" (sin `movimiento`) no cambia el render de hoy."""
    preset = Preset(
        id="neutro", nombre="Neutro", estilo_de_imagen="flat cartoon", segundos_por_imagen=3.0
    )

    ajustes = aplicar_preset_a_ajustes_de_render(preset)

    assert ajustes.zoom_incremento_por_cuadro == ZOOM_INCREMENTO_POR_CUADRO
    assert ajustes.zoom_maximo == ZOOM_MAXIMO
    assert ajustes.segundos_por_imagen == 3.0


def test_preset_con_movimiento_personalizado_sobreescribe_el_zoom() -> None:
    preset = Preset(
        id="zoom-fuerte",
        nombre="Zoom fuerte",
        estilo_de_imagen="flat cartoon",
        segundos_por_imagen=3.0,
        movimiento={"tipo": "zoom_suave", "zoom_maximo": 1.3, "incremento_por_cuadro": 0.002},
    )

    ajustes = aplicar_preset_a_ajustes_de_render(preset)

    assert ajustes.zoom_maximo == 1.3
    assert ajustes.zoom_incremento_por_cuadro == 0.002


def test_preset_con_tipo_de_movimiento_no_soportado_levanta_error_de_usuario() -> None:
    preset = Preset(
        id="futuro",
        nombre="Futuro",
        estilo_de_imagen="flat cartoon",
        segundos_por_imagen=3.0,
        movimiento={"tipo": "sacudida"},
    )

    with pytest.raises(ErrorDeUsuario) as excinfo:
        aplicar_preset_a_ajustes_de_render(preset)

    assert excinfo.value.codigo == "tipo_de_movimiento_no_soportado"
