"""Tests de `kota.core.subtitulos_ass`: generación de un `.ass` parseable."""

from __future__ import annotations

import re
from pathlib import Path

from kota.core.plan_de_render import PlanDeSubtitulo
from kota.core.subtitulos_ass import (
    ALTO_16_9,
    ANCHO_16_9,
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
