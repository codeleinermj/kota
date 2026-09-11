"""Tests de `kota.core.pedido`: texto del pedido de prompts (Requisito 6)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from kota.core import pedido
from kota.core.esquema import Escena
from kota.core.pedido import ESTILO_POR_DEFECTO, FORMATO_POR_DEFECTO, texto_del_pedido

RUTA_DEL_MODULO = Path(pedido.__file__)


def _escenas(numeros: list[int]) -> list[Escena]:
    return [Escena(numero=numero, texto=f"Texto de la escena {numero}.") for numero in numeros]


def test_una_linea_por_escena_empezando_con_su_numero() -> None:
    texto = texto_del_pedido(_escenas([1, 2, 3]), estilo="flat cartoon")

    for numero in (1, 2, 3):
        assert f"\n{numero}. Texto de la escena {numero}." in texto


def test_numera_con_el_numero_de_escena_y_no_con_la_posicion() -> None:
    """Un LLM que renumera rompe la correspondencia antes de que exista un archivo."""
    texto = texto_del_pedido(_escenas([5, 6, 7]), estilo="flat cartoon")

    assert "5. Texto de la escena 5." in texto
    assert "7. Texto de la escena 7." in texto
    assert "1. Texto de la escena 5." not in texto


def test_el_numero_va_sin_ceros_a_la_izquierda() -> None:
    texto = texto_del_pedido(_escenas([47]), estilo="flat cartoon")

    assert "47. Texto de la escena 47." in texto
    assert "047." not in texto


def test_la_cantidad_exacta_de_escenas_aparece_en_las_reglas() -> None:
    texto = texto_del_pedido(_escenas([1, 2, 3]), estilo="flat cartoon")

    assert "exactamente 3 prompts" in texto


def test_el_estilo_y_el_formato_aparecen_juntos_al_final_de_la_instruccion() -> None:
    texto = texto_del_pedido(_escenas([1]), estilo="flat cartoon", formato="9:16")

    assert '"flat cartoon, 9:16"' in texto


def test_el_formato_por_defecto_es_16_9() -> None:
    texto = texto_del_pedido(_escenas([1]), estilo="flat cartoon")

    assert f'"flat cartoon, {FORMATO_POR_DEFECTO}"' in texto


@pytest.mark.parametrize("estilo_vacio", ["", "   ", "\n\t"])
def test_estilo_vacio_o_en_blanco_usa_el_estilo_por_defecto(estilo_vacio: str) -> None:
    texto = texto_del_pedido(_escenas([1]), estilo=estilo_vacio)

    assert f'"{ESTILO_POR_DEFECTO}, {FORMATO_POR_DEFECTO}"' in texto


def test_incluye_la_instruccion_de_no_renumerar() -> None:
    texto = texto_del_pedido(_escenas([1, 2]), estilo="flat cartoon")

    assert "no los renumeres" in texto


def test_incluye_las_reglas_portadas_del_boceto() -> None:
    texto = texto_del_pedido(_escenas([1, 2]), estilo="flat cartoon")

    assert "INGLÉS" in texto
    assert "ESPAÑOL" in texto
    assert "MISMO personaje" in texto
    assert "nada más que la lista de prompts" in texto
    assert "continúa" in texto
    assert "ESCENAS:" in texto


def test_el_modulo_no_importa_ningun_catalogo_de_estilos() -> None:
    """Requisito 6: el estilo entra por parámetro; el catálogo es otro change."""
    arbol = ast.parse(RUTA_DEL_MODULO.read_text(encoding="utf-8"))
    importados = {
        nodo.module
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.ImportFrom) and nodo.module is not None
    } | {
        alias.name
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.Import)
        for alias in nodo.names
    }

    assert importados <= {"__future__", "collections.abc", "kota.core.esquema"}
    assert not [modulo for modulo in importados if "estilo" in modulo]


def test_el_unico_fragmento_de_estilo_hardcodeado_es_el_por_defecto() -> None:
    """No hay catálogo: ninguna colección de estilos a nivel de módulo."""
    constantes_publicas = {
        nombre: valor
        for nombre, valor in vars(pedido).items()
        if nombre.isupper() and not nombre.startswith("_")
    }

    assert constantes_publicas == {
        "ESTILO_POR_DEFECTO": ESTILO_POR_DEFECTO,
        "FORMATO_POR_DEFECTO": FORMATO_POR_DEFECTO,
    }
