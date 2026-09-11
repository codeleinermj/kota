"""Tests de `kota.core.ffmpeg`: localización del binario y ejecución con timeout/cancelación.

Los tests de cancelación (`test_ejecutar_ffmpeg_cancelar_*`) corren FFmpeg de
verdad con `-re` (lee la entrada a ritmo real, no "lo más rápido posible"):
eso hace que un comando con `d=5` tarde ~5s de reloj de verdad en vez de
terminar casi al instante, así que activar `cancelar` a mitad de camino
ejercita la muerte real del proceso, no un mock. El resto mockea
`subprocess.Popen` (o corre un comando real cortito) para no depender de que
algo falle o tarde de verdad.
"""

from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path

import pytest

from kota.core import ffmpeg
from kota.core.errores import ErrorDeSistema, ErrorDeUsuario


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
    # El cambio a `Popen` internamente no debería cambiar la forma de lo que
    # devuelve `ejecutar_ffmpeg`: sigue siendo un `CompletedProcess` de verdad.
    assert isinstance(resultado, subprocess.CompletedProcess)
    assert isinstance(resultado.stdout, bytes)
    assert isinstance(resultado.stderr, bytes)


def test_ejecutar_ffmpeg_con_evento_de_cancelar_que_nunca_se_activa_funciona_igual(
    tmp_path: Path,
) -> None:
    """Pasar `cancelar` sin activarlo nunca no cambia nada (regresión del parámetro nuevo)."""
    destino = tmp_path / "color2.mp4"
    cancelar = threading.Event()

    resultado = ffmpeg.ejecutar_ffmpeg(
        ["-f", "lavfi", "-i", "color=c=green:s=16x16:d=0.1", "-frames:v", "1", str(destino)],
        cancelar=cancelar,
    )

    assert resultado.returncode == 0
    assert destino.is_file()


def test_ejecutar_ffmpeg_comando_que_falla_levanta_error_de_sistema(tmp_path: Path) -> None:
    with pytest.raises(ErrorDeSistema) as excepcion:
        ffmpeg.ejecutar_ffmpeg(["-i", str(tmp_path / "no-existe.png"), str(tmp_path / "out.mp4")])

    assert excepcion.value.codigo == "ffmpeg_fallo"


class _PopenColgado:
    """Doble de `Popen` que nunca termina por sí solo: cada `communicate()` vence.

    `terminate()`/`kill()` lo marcan como muerto (`_matar_proceso` en
    `ffmpeg.py` llama a `communicate()` de nuevo después, y ahí es donde tiene
    que dejar de levantar `TimeoutExpired`).
    """

    def __init__(self, comando: list[str]) -> None:
        self.comando = comando
        self.returncode: int | None = None
        self.pid = 4242
        self._muerto = False

    def communicate(self, timeout: float | None = None) -> tuple[bytes, bytes]:
        if self._muerto:
            self.returncode = 0
            return b"", b"atascado"
        raise subprocess.TimeoutExpired(cmd=self.comando, timeout=timeout or 0, stderr=b"")

    def terminate(self) -> None:
        self._muerto = True

    def kill(self) -> None:
        self._muerto = True


def test_ejecutar_ffmpeg_timeout_levanta_error_de_sistema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ffmpeg.subprocess, "Popen", lambda comando, **_kw: _PopenColgado(comando))

    with pytest.raises(ErrorDeSistema) as excepcion:
        ffmpeg.ejecutar_ffmpeg(["-version"], timeout=0.05)

    assert excepcion.value.codigo == "ffmpeg_timeout"
    assert "atascado" in excepcion.value.mensaje


def test_ejecutar_ffmpeg_antepone_y_y_loglevel_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """El comando siempre se arma como `[ffmpeg, -y, -loglevel, error, *argumentos]`."""
    comandos_vistos: list[list[str]] = []

    class _PopenFalso:
        def __init__(self, comando: list[str]) -> None:
            comandos_vistos.append(comando)
            self.returncode = 0
            self.pid = 1234

        def communicate(self, timeout: float | None = None) -> tuple[bytes, bytes]:
            return b"", b""

    monkeypatch.setattr(ffmpeg.subprocess, "Popen", lambda comando, **_kw: _PopenFalso(comando))

    ffmpeg.ejecutar_ffmpeg(["-version"])

    assert comandos_vistos[0][1:4] == ["-y", "-loglevel", "error"]
    assert comandos_vistos[0][-1] == "-version"


# --- Cancelación real (change `cancelacion-real-mata-proceso`) -----------------


def test_ejecutar_ffmpeg_cancelar_mata_el_proceso_en_pocos_segundos(tmp_path: Path) -> None:
    """Activar `cancelar` a mitad de un FFmpeg real corta la espera, no los 5s completos.

    `-re` (lee la entrada a ritmo real) es lo que hace que este comando
    efectivamente tarde ~5s de reloj si nadie lo cancela (confirmado a mano:
    ~4.5s), así que si `ejecutar_ffmpeg` vuelve mucho antes es porque de
    verdad mató el proceso, no porque el comando ya había terminado solo.
    """
    destino = tmp_path / "cancelado.mp4"
    cancelar = threading.Event()
    momento_de_cancelar: list[float] = []

    def _cancelar_pronto() -> None:
        time.sleep(0.3)
        momento_de_cancelar.append(time.monotonic())
        cancelar.set()

    hilo = threading.Thread(target=_cancelar_pronto)
    hilo.start()
    try:
        with pytest.raises(ErrorDeUsuario) as excepcion:
            ffmpeg.ejecutar_ffmpeg(
                ["-re", "-f", "lavfi", "-i", "color=c=red:s=64x64:r=30:d=5", str(destino)],
                cancelar=cancelar,
            )
    finally:
        hilo.join()

    transcurrido = time.monotonic() - momento_de_cancelar[0]
    assert excepcion.value.codigo == "render_cancelado"
    # Bien por debajo de los ~4.5s que tardaría el comando completo, y
    # acotado por `_MARGEN_ANTES_DE_KILL` (2s) + el polling.
    assert transcurrido < 3.0


def test_ejecutar_ffmpeg_cancelar_no_deja_el_proceso_corriendo_de_fondo(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """El proceso de FFmpeg real queda efectivamente muerto, no solo "la función volvió".

    Envuelve `subprocess.Popen` para quedarse con la referencia real del
    proceso y, después de que `ejecutar_ffmpeg` levante la cancelación,
    verifica con `Popen.poll()` (no `None` = ya terminó) que no sigue vivo
    consumiendo CPU de fondo — la preocupación original del usuario.
    """
    destino = tmp_path / "cancelado2.mp4"
    cancelar = threading.Event()
    procesos: list[subprocess.Popen[bytes]] = []
    popen_real = ffmpeg.subprocess.Popen

    def _popen_que_registra(comando: list[str], **kwargs: object) -> subprocess.Popen[bytes]:
        proceso = popen_real(comando, **kwargs)
        procesos.append(proceso)
        return proceso

    monkeypatch.setattr(ffmpeg.subprocess, "Popen", _popen_que_registra)
    hilo = threading.Timer(0.3, cancelar.set)
    hilo.start()
    try:
        with pytest.raises(ErrorDeUsuario):
            ffmpeg.ejecutar_ffmpeg(
                ["-re", "-f", "lavfi", "-i", "color=c=blue:s=64x64:r=30:d=5", str(destino)],
                cancelar=cancelar,
            )
    finally:
        hilo.join()

    assert len(procesos) == 1
    assert procesos[0].poll() is not None


def test_matar_proceso_escala_a_kill_si_terminate_no_alcanza() -> None:
    """Si `terminate()` no basta y el proceso sigue sin responder, se escala a `kill()`."""

    class _PopenTerco:
        """Un proceso que ignora `terminate()` (sigue "vivo") pero sí responde a `kill()`."""

        def __init__(self) -> None:
            self.terminado = False
            self.matado = False

        def terminate(self) -> None:
            self.terminado = True

        def kill(self) -> None:
            self.matado = True

        def communicate(self, timeout: float | None = None) -> tuple[bytes, bytes]:
            if not self.matado:
                raise subprocess.TimeoutExpired(cmd=["ffmpeg"], timeout=timeout or 0, stderr=b"")
            return b"", b"stderr final"

    proceso = _PopenTerco()

    stderr = ffmpeg._matar_proceso(proceso)

    assert proceso.terminado
    assert proceso.matado
    assert stderr == b"stderr final"


def test_ejecutar_ffmpeg_loguea_el_comando_en_debug(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("DEBUG", logger="kota.core.ffmpeg")

    ffmpeg.ejecutar_ffmpeg(
        ["-f", "lavfi", "-i", "nullsrc=s=2x2:d=0.1", "-frames:v", "1", "-f", "null", "-"]
    )

    mensajes = [registro.message for registro in caplog.records]
    assert any("Comando ffmpeg" in mensaje and "-loglevel" in mensaje for mensaje in mensajes)
