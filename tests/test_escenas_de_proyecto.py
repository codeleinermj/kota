"""Tests de `kota.core.escenas`: las operaciones de escenas sobre un `Proyecto`.

Requisito 7 de la propuesta. El nombre del archivo **no** es `test_escenas.py`:
pytest resuelve el nombre de módulo por basename (no hay `__init__.py` en
`tests/`) y colisionaría con `tests/caracterizacion_boceto/test_escenas.py`, que
está congelado (D1).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from kota.core import escenas as escenas_de_proyecto
from kota.core import proyecto as nucleo_proyecto
from kota.core.errores import ErrorDeUsuario
from kota.core.escenas import aplicar_division, comparar_division, generar_pedido
from kota.core.esquema import SCHEMA_VERSION, Escena, Proyecto

GUION = "# Introducción\nHoy vamos a ver tres trucos para editar video mucho más rápido."
GUION_MAS_LARGO = (
    "# Introducción\nHoy vamos a ver tres trucos para editar video mucho más rápido.\n\n"
    "# Primer truco\nEl primero es el más simple de todos y se hace en dos clics.\n\n"
    "# Segundo truco\nEl segundo necesita un poco más de paciencia, pero vale la pena."
)


def _proyecto_nuevo(**extra: object) -> Proyecto:
    """Un `Proyecto` en memoria, sin tocar disco (no hace falta `kota_datos_tmp`)."""
    return Proyecto(
        schema_version=SCHEMA_VERSION,
        id="a1b2c3d4",
        nombre="Mi video",
        creado=datetime.now(UTC),
        **extra,  # type: ignore[arg-type]
    )


# --- aplicar_division --------------------------------------------------------


def test_aplicar_division_guarda_guion_escenas_y_segundos_por_imagen() -> None:
    original = _proyecto_nuevo()

    actualizado = aplicar_division(original, GUION, segundos_por_imagen=4.0)

    assert actualizado.guion == GUION
    assert actualizado.segundos_por_imagen == 4.0
    assert actualizado.escenas
    assert [escena.numero for escena in actualizado.escenas] == list(
        range(1, len(actualizado.escenas) + 1)
    )
    assert actualizado.escenas[0].capitulo == "Introducción"
    # El proyecto original no se modifica.
    assert original.guion == ""
    assert original.escenas == []


def test_aplicar_division_con_segundos_none_reutiliza_el_del_proyecto() -> None:
    original = _proyecto_nuevo(segundos_por_imagen=8.0)

    actualizado = aplicar_division(original, GUION_MAS_LARGO)

    assert actualizado.segundos_por_imagen == 8.0
    assert (
        actualizado.escenas
        == aplicar_division(original, GUION_MAS_LARGO, segundos_por_imagen=8.0).escenas
    )


def test_aplicar_division_con_segundos_invalido_levanta_error_de_usuario() -> None:
    with pytest.raises(ErrorDeUsuario) as excepcion:
        aplicar_division(_proyecto_nuevo(), GUION, segundos_por_imagen=0)

    assert excepcion.value.codigo == "segundos_por_imagen_invalido"


def test_aplicar_division_sobre_un_proyecto_sin_pedido_nunca_falla() -> None:
    proyecto = aplicar_division(_proyecto_nuevo(), GUION_MAS_LARGO, segundos_por_imagen=3.0)

    redividido = aplicar_division(proyecto, GUION_MAS_LARGO, segundos_por_imagen=10.0)

    assert redividido.pedido_generado_en is None
    assert len(redividido.escenas) != len(proyecto.escenas)


# --- generar_pedido ----------------------------------------------------------


def test_generar_pedido_setea_pedido_generado_en_y_devuelve_el_texto() -> None:
    proyecto = aplicar_division(_proyecto_nuevo(), GUION)

    actualizado, texto = generar_pedido(proyecto, estilo="flat cartoon")

    assert actualizado.pedido_generado_en is not None
    assert actualizado.pedido_generado_en.tzinfo is not None
    assert actualizado.pedido_generado_en.utcoffset() == UTC.utcoffset(None)
    assert f"{proyecto.escenas[0].numero}. {proyecto.escenas[0].texto}" in texto
    assert proyecto.pedido_generado_en is None  # el original queda intacto


def test_generar_pedido_sin_escenas_levanta_error_de_usuario() -> None:
    with pytest.raises(ErrorDeUsuario) as excepcion:
        generar_pedido(_proyecto_nuevo(), estilo="flat cartoon")

    assert excepcion.value.codigo == "sin_escenas"


# --- División congelada (Requisito 7) ---------------------------------------


def _proyecto_congelado() -> Proyecto:
    dividido = aplicar_division(_proyecto_nuevo(), GUION_MAS_LARGO, segundos_por_imagen=3.0)
    congelado, _ = generar_pedido(dividido, estilo="flat cartoon")
    return congelado


def test_redividir_distinto_con_pedido_generado_levanta_division_congelada() -> None:
    congelado = _proyecto_congelado()

    with pytest.raises(ErrorDeUsuario) as excepcion:
        aplicar_division(congelado, GUION_MAS_LARGO, segundos_por_imagen=12.0)

    assert excepcion.value.codigo == "division_congelada"
    assert str(len(congelado.escenas)) in excepcion.value.mensaje
    # El proyecto queda intacto.
    assert congelado.pedido_generado_en is not None
    assert congelado.segundos_por_imagen == 3.0


def test_el_mensaje_de_division_congelada_trae_los_numeros_antes_y_despues() -> None:
    congelado = _proyecto_congelado()
    esperadas = len(
        aplicar_division(_proyecto_nuevo(), GUION_MAS_LARGO, segundos_por_imagen=12.0).escenas
    )

    with pytest.raises(ErrorDeUsuario) as excepcion:
        aplicar_division(congelado, GUION_MAS_LARGO, segundos_por_imagen=12.0)

    assert f"de {len(congelado.escenas)} a {esperadas} escenas" in excepcion.value.mensaje


def test_forzar_aplica_resetea_el_pedido_y_loguea_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    congelado = _proyecto_congelado()

    with caplog.at_level("WARNING"):
        forzado = aplicar_division(
            congelado, GUION_MAS_LARGO, segundos_por_imagen=12.0, forzar=True
        )

    assert forzado.pedido_generado_en is None
    assert forzado.segundos_por_imagen == 12.0
    assert len(forzado.escenas) != len(congelado.escenas)
    assert any("prompts" in registro.getMessage() for registro in caplog.records)


def test_redividir_identico_es_un_no_op_que_conserva_el_pedido() -> None:
    congelado = _proyecto_congelado()

    redividido = aplicar_division(congelado, GUION_MAS_LARGO, segundos_por_imagen=3.0)

    assert redividido.pedido_generado_en == congelado.pedido_generado_en
    assert redividido.escenas == congelado.escenas


# --- comparar_division -------------------------------------------------------


def test_comparar_division_detecta_cantidad_distinta() -> None:
    guardadas = [Escena(numero=1, texto="Uno."), Escena(numero=2, texto="Dos.")]
    nuevas = [Escena(numero=1, texto="Uno.")]

    cambio = comparar_division(guardadas, nuevas)

    assert cambio.escenas_antes == 2
    assert cambio.escenas_despues == 1
    assert cambio.rompe_correspondencia is True


def test_comparar_division_detecta_texto_distinto_con_la_misma_cantidad() -> None:
    guardadas = [Escena(numero=1, texto="Uno."), Escena(numero=2, texto="Dos.")]
    nuevas = [Escena(numero=1, texto="Uno."), Escena(numero=2, texto="Dos, cambiada.")]

    cambio = comparar_division(guardadas, nuevas)

    assert cambio.numeros_con_texto_distinto == [2]
    assert cambio.rompe_correspondencia is True


def test_comparar_division_de_dos_divisiones_iguales_no_rompe_nada() -> None:
    escenas = [Escena(numero=1, texto="Uno."), Escena(numero=2, texto="Dos.")]

    cambio = comparar_division(escenas, list(escenas))

    assert cambio.numeros_con_texto_distinto == []
    assert cambio.rompe_correspondencia is False
    assert cambio.escenas_antes == cambio.escenas_despues == 2


def test_comparar_division_no_modifica_las_listas_que_recibe() -> None:
    guardadas = [Escena(numero=1, texto="Uno.")]
    nuevas = [Escena(numero=1, texto="Uno, cambiada.")]

    comparar_division(guardadas, nuevas)

    assert [escena.texto for escena in guardadas] == ["Uno."]
    assert [escena.texto for escena in nuevas] == ["Uno, cambiada."]


# --- Nada se escribe en disco hasta que el llamador guarda -------------------


def test_ninguna_funcion_del_modulo_escribe_el_proyecto_json(kota_datos_tmp: Path) -> None:
    creado = nucleo_proyecto.crear("Mi video")
    ruta = nucleo_proyecto.carpeta_de_proyecto(creado.id) / "proyecto.json"
    antes = ruta.read_text(encoding="utf-8")

    dividido = aplicar_division(creado, GUION_MAS_LARGO)
    generar_pedido(dividido, estilo="flat cartoon")

    assert ruta.read_text(encoding="utf-8") == antes

    nucleo_proyecto.guardar(dividido)
    assert ruta.read_text(encoding="utf-8") != antes


def test_el_modulo_no_importa_nada_de_kota_core_proyecto() -> None:
    """`kota.core.proyecto` es el único módulo con permiso de escribir (D1)."""
    codigo = Path(escenas_de_proyecto.__file__).read_text(encoding="utf-8")

    assert "from kota.core.proyecto import" not in codigo
    assert "import kota.core.proyecto" not in codigo


# --- Integración: round-trip por JSON ---------------------------------------


def test_round_trip_crear_dividir_guardar_cargar_conserva_escenas_y_capitulos(
    kota_datos_tmp: Path,
) -> None:
    creado = nucleo_proyecto.crear("Mi video")

    dividido = aplicar_division(creado, GUION_MAS_LARGO, segundos_por_imagen=4.0)
    nucleo_proyecto.guardar(dividido)
    cargado = nucleo_proyecto.cargar(creado.id)

    assert cargado.escenas == dividido.escenas
    assert cargado.guion == GUION_MAS_LARGO
    assert cargado.segundos_por_imagen == 4.0
    assert [escena.capitulo for escena in cargado.escenas if escena.capitulo] == [
        "Introducción",
        "Primer truco",
        "Segundo truco",
    ]

    datos_en_disco = json.loads(
        (nucleo_proyecto.carpeta_de_proyecto(creado.id) / "proyecto.json").read_text(
            encoding="utf-8"
        )
    )
    assert datos_en_disco["escenas"][0]["capitulo"] == "Introducción"
