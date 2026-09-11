"""Tests de `kota.core.subtitulos_ass`: generación de un `.ass` parseable."""

from __future__ import annotations

import re
from pathlib import Path

from kota.core.plan_de_render import PlanDeSubtitulo
from kota.core.subtitulos_ass import (
    ALTO_16_9,
    ANCHO_16_9,
    COLOR_ASS_ROJO,
    FUENTE_MANUSCRITA,
    generar_ass,
)

_PATRON_DIALOGO = re.compile(
    r"^Dialogue: 0,(?P<inicio>[\d:.]+),(?P<fin>[\d:.]+),Default,,0,0,0,,(?P<texto>.*)$"
)


def test_generar_ass_produce_un_evento_por_subtitulo_con_los_tiempos_correctos(
    tmp_path: Path,
) -> None:
    subtitulos = [
        PlanDeSubtitulo(texto="Hola mundo", inicio=0.0, fin=1.5),
        PlanDeSubtitulo(texto="segunda linea", inicio=1.5, fin=3.2),
        PlanDeSubtitulo(texto="y la tercera", inicio=3.2, fin=4.0),
    ]
    destino = tmp_path / "subs.ass"

    ruta = generar_ass(subtitulos, destino)

    assert ruta == destino
    contenido = destino.read_text(encoding="utf-8")
    dialogos = [
        _PATRON_DIALOGO.match(linea)
        for linea in contenido.splitlines()
        if linea.startswith("Dialogue:")
    ]
    assert len(dialogos) == 3
    assert all(dialogo is not None for dialogo in dialogos)
    assert dialogos[0]["inicio"] == "0:00:00.00"
    assert dialogos[0]["fin"] == "0:00:01.50"
    assert dialogos[1]["texto"] == "segunda linea"


def test_generar_ass_ordena_los_subtitulos_por_inicio(tmp_path: Path) -> None:
    subtitulos = [
        PlanDeSubtitulo(texto="segundo", inicio=5.0, fin=6.0),
        PlanDeSubtitulo(texto="primero", inicio=0.0, fin=1.0),
    ]
    destino = tmp_path / "subs.ass"

    generar_ass(subtitulos, destino)

    textos = [
        _PATRON_DIALOGO.match(linea)["texto"]
        for linea in destino.read_text(encoding="utf-8").splitlines()
        if linea.startswith("Dialogue:")
    ]
    assert textos == ["primero", "segundo"]


def test_generar_ass_escapa_llaves_y_convierte_saltos_de_linea(tmp_path: Path) -> None:
    subtitulos = [PlanDeSubtitulo(texto="uno {con llaves}\ny salto", inicio=0.0, fin=1.0)]
    destino = tmp_path / "subs.ass"

    generar_ass(subtitulos, destino)

    linea_dialogo = next(
        linea for linea in destino.read_text(encoding="utf-8").splitlines() if "Dialogue:" in linea
    )
    texto = _PATRON_DIALOGO.match(linea_dialogo)["texto"]
    assert "{" not in texto
    assert "}" not in texto
    assert texto == "uno (con llaves)\\Ny salto"


def test_generar_ass_usa_la_resolucion_pedida(tmp_path: Path) -> None:
    destino = tmp_path / "subs.ass"

    generar_ass([], destino, ancho=1080, alto=1920)

    contenido = destino.read_text(encoding="utf-8")
    assert "PlayResX: 1080" in contenido
    assert "PlayResY: 1920" in contenido
    # El helper por defecto sigue siendo 16:9 para quien no pase nada.
    assert (ANCHO_16_9, ALTO_16_9) == (1920, 1080)


# --- Fuente manuscrita y palabra clave (change `doodle-textura-y-subtitulos`) --


def test_color_ass_rojo_esta_en_formato_bgr_no_rgb() -> None:
    """Guarda contra el error común: ASS es `&HBBGGRR&`, no `&HRRGGBB&` (RGB)."""
    assert COLOR_ASS_ROJO == "&H0000FF&"


def test_generar_ass_con_fuente_manuscrita_usa_el_fontname_correcto(tmp_path: Path) -> None:
    destino = tmp_path / "subs.ass"

    generar_ass([], destino, fuente=FUENTE_MANUSCRITA)

    contenido = destino.read_text(encoding="utf-8")
    lineas_de_estilo = [linea for linea in contenido.splitlines() if linea.startswith("Style:")]
    assert len(lineas_de_estilo) == 1
    assert lineas_de_estilo[0].split(",")[1] == FUENTE_MANUSCRITA


def test_generar_ass_resalta_la_palabra_clave_y_deja_el_resto_sin_tag(tmp_path: Path) -> None:
    subtitulos = [
        PlanDeSubtitulo(texto="un incendio grande", inicio=0.0, fin=1.0, indice_palabra_clave=1)
    ]
    destino = tmp_path / "subs.ass"

    generar_ass(subtitulos, destino, color_de_palabra_clave=COLOR_ASS_ROJO)

    linea_dialogo = next(
        linea for linea in destino.read_text(encoding="utf-8").splitlines() if "Dialogue:" in linea
    )
    texto = _PATRON_DIALOGO.match(linea_dialogo)["texto"]
    assert texto == "un {\\c&H0000FF&}incendio{\\c&HFFFFFF&} grande"
    # Ninguna otra palabra lleva el tag de color.
    assert texto.count("\\c&H0000FF&") == 1


def test_generar_ass_sin_color_de_palabra_clave_no_agrega_tags_aunque_haya_indice(
    tmp_path: Path,
) -> None:
    """Regresión: un `.ass` sin `color_de_palabra_clave` (el default) es texto plano de siempre."""
    subtitulos = [
        PlanDeSubtitulo(texto="un incendio grande", inicio=0.0, fin=1.0, indice_palabra_clave=1)
    ]
    destino = tmp_path / "subs.ass"

    generar_ass(subtitulos, destino)

    linea_dialogo = next(
        linea for linea in destino.read_text(encoding="utf-8").splitlines() if "Dialogue:" in linea
    )
    texto = _PATRON_DIALOGO.match(linea_dialogo)["texto"]
    assert texto == "un incendio grande"
    assert "\\c" not in texto
