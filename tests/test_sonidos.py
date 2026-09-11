"""Tests de `kota.core.sonidos`: SFX sintetizados con FFmpeg puro (change `doodle-sonidos`).

Pocos tests a propósito (ver el pedido del change): que la síntesis produzca
un WAV válido de la duración esperada, y que la caché en disco no vuelva a
invocar FFmpeg la segunda vez. El resto (mezcla real en el render) se testea
en `tests/test_render.py`, que es donde vive el resto del pipeline de audio.
"""

from __future__ import annotations

import wave
from pathlib import Path

import pytest

from kota.core import sonidos


def test_generar_pop_produce_un_wav_mono_de_la_duracion_esperada(tmp_path: Path) -> None:
    destino = sonidos.generar_pop(tmp_path / "pop.wav")

    assert destino.is_file()
    with wave.open(str(destino), "rb") as archivo:
        duracion = archivo.getnframes() / archivo.getframerate()
        assert duracion == pytest.approx(sonidos.POP_DURACION_SEGUNDOS, abs=0.01)
        assert archivo.getnchannels() == 1


@pytest.mark.parametrize(
    ("generador", "duracion_esperada"),
    [
        (sonidos.generar_whoosh, sonidos.WHOOSH_DURACION_SEGUNDOS),
        (sonidos.generar_lapiz, sonidos.LAPIZ_DURACION_SEGUNDOS),
    ],
)
def test_generar_whoosh_y_lapiz_producen_wavs_validos_de_la_duracion_esperada(
    generador, duracion_esperada: float, tmp_path: Path
) -> None:
    """`whoosh`/`lapiz` están preparados (sin disparador real todavía, ver el
    docstring del módulo), pero la síntesis en sí tiene que funcionar igual
    que `generar_pop`."""
    destino = generador(tmp_path / "sfx.wav")

    assert destino.is_file()
    with wave.open(str(destino), "rb") as archivo:
        duracion = archivo.getnframes() / archivo.getframerate()
        assert duracion == pytest.approx(duracion_esperada, abs=0.01)


def test_obtener_pop_cacheado_no_vuelve_a_invocar_ffmpeg_la_segunda_vez(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """El WAV se genera una sola vez: la segunda llamada reusa el archivo en disco."""
    llamadas = 0
    generar_pop_original = sonidos.generar_pop

    def _generar_pop_contado(destino: Path) -> Path:
        nonlocal llamadas
        llamadas += 1
        return generar_pop_original(destino)

    monkeypatch.setattr(sonidos, "generar_pop", _generar_pop_contado)

    primero = sonidos.obtener_pop_cacheado(tmp_path)
    segundo = sonidos.obtener_pop_cacheado(tmp_path)

    assert primero == segundo == tmp_path / sonidos.NOMBRE_ARCHIVO_POP
    assert llamadas == 1
