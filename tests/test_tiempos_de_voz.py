"""Tests de `kota.providers.tiempos`: sílabas en español y reparto aproximado.

Requisito 7 de la propuesta de `core-voz-enchufable`.
"""

from __future__ import annotations

import pytest

from kota.providers.tiempos import (
    PAUSA_TRAS_PUNTUACION_FUERTE,
    PAUSA_TRAS_PUNTUACION_SUAVE,
    contar_silabas,
    duracion_estimada,
    repartir_palabras_por_silabas,
)

# --- Conteo de sílabas -------------------------------------------------------


@pytest.mark.parametrize(
    ("palabra", "silabas"),
    [
        ("sol", 1),  # monosílaba
        ("hola", 2),
        ("aire", 2),  # diptongo ai
        ("cielo", 2),  # diptongo ie
        ("guion", 1),  # triptongo-ish uio: monosílaba según la RAE
        ("buey", 1),  # triptongo con y final
        ("muy", 1),  # y final cuenta como vocal débil
        ("rey", 1),
        ("ayer", 2),  # y seguida de vocal es consonante
        ("yo", 1),
        ("y", 1),  # la conjunción
        ("dia", 1),  # sin tilde, diptongo
        ("día", 2),  # con tilde, hiato
        ("país", 2),  # hiato por débil acentuada
        ("leer", 2),  # hiato por vocales iguales
        ("aéreo", 4),  # dos hiatos de vocales fuertes
        ("área", 3),
        ("corazón", 3),
        ("murciélago", 4),  # ié es diptongo: la tilde está en la fuerte
        ("pingüino", 3),  # üi es diptongo
        ("ahora", 3),
        ("transformar", 3),
        ("desarrollo", 4),
    ],
)
def test_contar_silabas_casos_del_espanol(palabra: str, silabas: int) -> None:
    assert contar_silabas(palabra) == silabas


@pytest.mark.parametrize("token", ["1984", "pff", "...", "", "XML"])
def test_contar_silabas_nunca_devuelve_cero(token: str) -> None:
    """Un token sin vocales pesa 1: con peso 0 quedaría fuera del reparto."""
    assert contar_silabas(token) == 1


def test_contar_silabas_ignora_mayusculas() -> None:
    assert contar_silabas("HOLA") == contar_silabas("hola")


def test_contar_silabas_limite_conocido_del_hiato_de_prefijo() -> None:
    """`reunir` es `re-u-nir` (3) pero la heurística dice 2: límite documentado."""
    assert contar_silabas("reunir") == 2


# --- Reparto en la ventana de tiempo -----------------------------------------


@pytest.mark.parametrize("texto", ["", "   ", "\n\t "])
def test_repartir_texto_vacio_devuelve_lista_vacia(texto: str) -> None:
    assert repartir_palabras_por_silabas(texto, 0.0, 3.0) == []


def test_repartir_cubre_la_ventana_completa_y_es_contiguo() -> None:
    palabras = repartir_palabras_por_silabas("Hoy vamos a ver tres trucos.", 2.0, 8.0)

    assert [palabra.texto for palabra in palabras] == [
        "Hoy",
        "vamos",
        "a",
        "ver",
        "tres",
        "trucos.",
    ]
    assert palabras[0].inicio == 2.0
    assert palabras[-1].fin == 8.0
    for anterior, siguiente in zip(palabras, palabras[1:], strict=False):
        assert anterior.fin == siguiente.inicio


def test_repartir_una_sola_palabra_ocupa_toda_la_ventana() -> None:
    palabras = repartir_palabras_por_silabas("Hola", 1.0, 2.0)

    assert len(palabras) == 1
    assert (palabras[0].inicio, palabras[0].fin) == (1.0, 2.0)


def test_repartir_reparte_por_silabas_y_no_por_caracteres() -> None:
    """`área` (4 letras, 3 sílabas) dura más que `guion` (5 letras, 1 sílaba).

    Es la inversión que el peso por caracteres del boceto (`len + 2`) no captura.
    """
    palabras = repartir_palabras_por_silabas("guion área", 0.0, 4.0)
    guion, area = palabras

    assert (guion.fin - guion.inicio) < (area.fin - area.inicio)
    assert pytest.approx((area.fin - area.inicio) / (guion.fin - guion.inicio), abs=0.01) == 3.0


def test_repartir_da_mas_tiempo_al_token_que_cierra_la_frase() -> None:
    """Dos palabras de 2 sílabas: la que termina en punto se queda con la pausa."""
    palabras = repartir_palabras_por_silabas("hola mundo.", 0.0, 10.0)
    hola, mundo = palabras

    esperado = 2.0 / (2.0 + 2.0 + PAUSA_TRAS_PUNTUACION_FUERTE) * 10.0
    assert pytest.approx(hola.fin - hola.inicio, abs=0.01) == esperado
    assert (mundo.fin - mundo.inicio) > (hola.fin - hola.inicio)


def test_la_pausa_suave_pesa_menos_que_la_fuerte() -> None:
    assert PAUSA_TRAS_PUNTUACION_SUAVE < PAUSA_TRAS_PUNTUACION_FUERTE

    con_coma = repartir_palabras_por_silabas("hola, mundo", 0.0, 10.0)[0]
    con_punto = repartir_palabras_por_silabas("hola. mundo", 0.0, 10.0)[0]

    assert (con_coma.fin - con_coma.inicio) < (con_punto.fin - con_punto.inicio)


def test_repartir_ventana_degenerada_no_rompe() -> None:
    """Con `inicio == fin` se usa el piso de duración, no se divide por cero."""
    palabras = repartir_palabras_por_silabas("hola mundo", 1.0, 1.0)

    assert len(palabras) == 2
    assert palabras[0].inicio == 1.0
    assert palabras[-1].fin >= palabras[0].inicio


# --- Duración estimada -------------------------------------------------------


def test_duracion_estimada_usa_el_ritmo_de_la_heuristica_de_division() -> None:
    from kota.core.guion import PALABRAS_POR_SEGUNDO

    assert duracion_estimada("una dos tres cuatro cinco") == 5 / PALABRAS_POR_SEGUNDO
    assert duracion_estimada("una dos tres", palabras_por_segundo=1.0) == 3.0


def test_duracion_estimada_de_texto_vacio_es_positiva() -> None:
    """Nunca 0: un `ResultadoSintesis` con duración 0 se rechaza."""
    assert duracion_estimada("") > 0
