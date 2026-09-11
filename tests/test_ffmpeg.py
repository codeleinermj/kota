"""Tests de `kota.core.ffmpeg`: localización del binario y ejecución con timeout.

`test_ejecutar_ffmpeg_comando_exitoso_genera_el_archivo` es el único que corre
FFmpeg de verdad (vía el binario de `imageio-ffmpeg`, ya en el venv); el resto
mockea `subprocess.run` para no depender de que un comando falle o tarde de
verdad.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from kota.core import ffmpeg
from kota.core.errores import ErrorDeSistema


def test_encontrar_ffmpeg_devuelve_una_ruta_valida() -> None:
    ruta = ffmpeg.encontrar_ffmpeg()

    assert ruta.is_file()


def test_encontrar_ffmpeg_se_cachea(monkeypatch: pytest.MonkeyPatch) -> None:
    """Segunda llamada no vuelve a consultar `shutil.which` (ver `lru_cache` en el docstring)."""
    ffmpeg.encontrar_ffmpeg()  # fuerza a que ya esté en caché antes de parchear `which`.

    def _which_que_explota(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("no debería volver a buscar: el resultado está cacheado")

    monkeypatch.setattr(ffmpeg.shutil, "which", _which_que_explota)

    assert ffmpeg.encontrar_ffmpeg().is_file()


def test_ejecutar_ffmpeg_comando_exitoso_genera_el_archivo(tmp_path: Path) -> None:
    destino = tmp_path / "color.mp4"

    resultado = ffmpeg.ejecutar_ffmpeg(
        [
            "-f",
            "lavfi",
            "-i",
            "color=c=red:s=16x16:d=0.1",
            "-frames:v",
            "1",
            str(destino),
        ]
    )

    assert resultado.returncode == 0
    assert destino.is_file()
    assert destino.stat().st_size > 0


def test_ejecutar_ffmpeg_comando_que_falla_levanta_error_de_sistema(tmp_path: Path) -> None:
    with pytest.raises(ErrorDeSistema) as excepcion:
        ffmpeg.ejecutar_ffmpeg(["-i", str(tmp_path / "no-existe.png"), str(tmp_path / "out.mp4")])

    assert excepcion.value.codigo == "ffmpeg_fallo"


def test_ejecutar_ffmpeg_timeout_levanta_error_de_sistema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _run_que_cuelga(
        comando: list[str], *, timeout: float, capture_output: bool, cwd: Path | None
    ) -> None:
        raise subprocess.TimeoutExpired(
            cmd=comando, timeout=timeout, output=b"", stderr=b"atascado"
        )

    monkeypatch.setattr(ffmpeg.subprocess, "run", _run_que_cuelga)

    with pytest.raises(ErrorDeSistema) as excepcion:
        ffmpeg.ejecutar_ffmpeg(["-version"], timeout=0.01)

    assert excepcion.value.codigo == "ffmpeg_timeout"
    assert "atascado" in excepcion.value.mensaje


def test_ejecutar_ffmpeg_antepone_y_y_loglevel_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """El comando siempre se arma como `[ffmpeg, -y, -loglevel, error, *argumentos]`."""
    comandos_vistos: list[list[str]] = []

    def _run_falso(comando: list[str], **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
        comandos_vistos.append(comando)
        return subprocess.CompletedProcess(comando, returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(ffmpeg.subprocess, "run", _run_falso)

    ffmpeg.ejecutar_ffmpeg(["-version"])

    assert comandos_vistos[0][1:4] == ["-y", "-loglevel", "error"]
    assert comandos_vistos[0][-1] == "-version"


def test_ejecutar_ffmpeg_loguea_el_comando_en_debug(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("DEBUG", logger="kota.core.ffmpeg")

    ffmpeg.ejecutar_ffmpeg(
        ["-f", "lavfi", "-i", "nullsrc=s=2x2:d=0.1", "-frames:v", "1", "-f", "null", "-"]
    )

    mensajes = [registro.message for registro in caplog.records]
    assert any("Comando ffmpeg" in mensaje and "-loglevel" in mensaje for mensaje in mensajes)
