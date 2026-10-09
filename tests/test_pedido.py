"""Tests de `kota.core.pedido`: texto del pedido de prompts (Requisito 6)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from kota.core import pedido
from kota.core.esquema import Escena
from kota.core.pedido import (
    ESTILO_POR_DEFECTO,
    FORMATO_POR_DEFECTO,
    TAMANO_DE_TANDA_DE_IMAGENES,
    escenas_de_video,
    texto_del_pedido,
)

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


# --- Tandas de TAMANO_DE_TANDA_DE_IMAGENES (Google Flow genera de a 20) -----


def test_con_veinte_escenas_o_menos_sigue_usando_un_solo_encabezado_escenas() -> None:
    texto = texto_del_pedido(_escenas(list(range(1, 21))), estilo="flat cartoon")

    assert "ESCENAS:" in texto
    assert "Tanda 1" not in texto


def test_con_mas_de_veinte_escenas_las_separa_en_tandas_de_veinte() -> None:
    texto = texto_del_pedido(_escenas(list(range(1, 26))), estilo="flat cartoon")

    assert "Tanda 1 (escenas 1 a 20):" in texto
    assert "Tanda 2 (escenas 21 a 25):" in texto
    assert "ESCENAS:" not in texto
    # Cada escena sigue apareciendo una sola vez, en la tanda que le toca.
    assert "1. Texto de la escena 1." in texto
    assert "20. Texto de la escena 20." in texto
    assert "21. Texto de la escena 21." in texto
    assert "25. Texto de la escena 25." in texto
    # La tanda 1 aparece ANTES que la tanda 2 en el texto.
    assert texto.index("Tanda 1") < texto.index("Tanda 2")


def test_tamano_de_tanda_es_configurable() -> None:
    texto = texto_del_pedido(_escenas([1, 2, 3, 4]), estilo="flat cartoon", tamano_de_tanda=2)

    assert "Tanda 1 (escenas 1 a 2):" in texto
    assert "Tanda 2 (escenas 3 a 4):" in texto


# --- escenas_de_video: reparto de punta a punta -------------------------------


def test_escenas_de_video_reparte_parejo_sin_pegarse_a_los_bordes() -> None:
    elegidas = sorted(escenas_de_video(_escenas(list(range(1, 41))), 6))

    assert len(elegidas) == 6
    # Ninguna pegada a la escena 1 ni a la 40: reparto por el CENTRO de cada
    # tramo, no por sus bordes (ver el docstring de la función).
    assert elegidas[0] > 1
    assert elegidas[-1] < 40
    # Estrictamente creciente y razonablemente parejo (ver docstring: se
    # reparte por el centro de 6 tramos iguales de 40/6 ≈ 6.7 escenas cada uno).
    huecos = [b - a for a, b in zip(elegidas, elegidas[1:], strict=False)]
    assert all(4 <= hueco <= 9 for hueco in huecos)


def test_escenas_de_video_cantidad_cero_no_marca_ninguna() -> None:
    assert escenas_de_video(_escenas(list(range(1, 11))), 0) == frozenset()


def test_escenas_de_video_cantidad_negativa_no_marca_ninguna() -> None:
    assert escenas_de_video(_escenas(list(range(1, 11))), -3) == frozenset()


def test_escenas_de_video_recorta_una_cantidad_mayor_al_total() -> None:
    elegidas = escenas_de_video(_escenas(list(range(1, 4))), 100)

    assert elegidas == frozenset({1, 2, 3})


def test_escenas_de_video_usa_el_numero_de_escena_no_la_posicion() -> None:
    """Las escenas numeradas no arrancan en 1 (ej. después de un capítulo):
    el resultado tiene que devolver esos números reales, no índices 0-based."""
    escenas = _escenas([10, 11, 12, 13])

    elegidas = escenas_de_video(escenas, 2)

    assert elegidas <= {10, 11, 12, 13}


# --- Marca [VIDEO] en el pedido -----------------------------------------------


def test_pedido_marca_video_en_la_escena_elegida_y_no_en_las_demas() -> None:
    texto = texto_del_pedido(_escenas([1, 2, 3]), estilo="flat cartoon", cantidad_de_video=1)

    # Solo cuenta líneas de escena ("N. [VIDEO] ..."), no la regla que
    # explica la marca (que también contiene el texto "[VIDEO]").
    lineas_de_escena = (linea for linea in texto.splitlines() if linea[:1].isdigit())
    lineas_con_video = [linea for linea in lineas_de_escena if "[VIDEO]" in linea]
    assert len(lineas_con_video) == 1


def test_pedido_sin_cantidad_de_video_no_marca_nada() -> None:
    texto = texto_del_pedido(_escenas([1, 2, 3]), estilo="flat cartoon")

    assert "[VIDEO]" not in texto
    assert "qué movimiento debería tener" not in texto
    assert "CUANDO GENERES LAS IMÁGENES Y LOS VIDEOS" not in texto
    assert "CUANDO GENERES LAS IMÁGENES (" in texto


def test_pedido_con_video_agrega_la_regla_de_movimiento() -> None:
    texto = texto_del_pedido(_escenas([1, 2]), estilo="flat cartoon", cantidad_de_video=1)

    assert "qué movimiento debería tener" in texto


def test_pedido_con_video_menciona_la_duracion_sugerida_si_se_pasa() -> None:
    texto = texto_del_pedido(
        _escenas([1, 2]), estilo="flat cartoon", cantidad_de_video=1, segundos_por_video=6.5
    )

    assert "aproximadamente 6.5 segundos" in texto


def test_pedido_con_video_pero_sin_segundos_no_inventa_una_duracion() -> None:
    texto = texto_del_pedido(_escenas([1, 2]), estilo="flat cartoon", cantidad_de_video=1)

    assert "aproximadamente" not in texto


def test_pedido_con_video_menciona_videos_en_las_instrucciones_finales() -> None:
    texto = texto_del_pedido(_escenas([1, 2]), estilo="flat cartoon", cantidad_de_video=1)

    assert "CUANDO GENERES LAS IMÁGENES Y LOS VIDEOS" in texto


# --- Instrucciones para generar las imágenes (bug real: subían "libremente") -


def test_incluye_instrucciones_de_nombrar_por_numero_y_armar_coleccion() -> None:
    texto = texto_del_pedido(
        _escenas([1, 2]), estilo="flat cartoon", nombre="Historia de Argentina"
    )

    assert "NÚMERO de su escena" in texto
    assert 'colección llamada "Historia de Argentina"' in texto
    assert "ordená la colección numéricamente" in texto


@pytest.mark.parametrize("nombre_vacio", ["", "   ", "\n\t", None])
def test_nombre_vacio_o_no_provisto_usa_mi_video_por_defecto(nombre_vacio) -> None:
    kwargs = {} if nombre_vacio is None else {"nombre": nombre_vacio}
    texto = texto_del_pedido(_escenas([1]), estilo="flat cartoon", **kwargs)

    assert 'colección llamada "mi video"' in texto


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
        "TAMANO_DE_TANDA_DE_IMAGENES": TAMANO_DE_TANDA_DE_IMAGENES,
    }
