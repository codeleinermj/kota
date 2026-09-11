"""Tests de `kota.providers.falso`: el proveedor de voz que usan todos los tests.

Requisito 2 de la propuesta de `core-voz-enchufable`. Nada acá toca la red ni la
raíz de datos real: el destino del audio siempre es un `tmp_path`.
"""

from __future__ import annotations

import wave
from pathlib import Path

import pytest

from kota.core.errores import ErrorDeUsuario
from kota.core.guion import PALABRAS_POR_SEGUNDO
from kota.providers.falso import TASA_DE_MUESTREO, ProveedorDeVozFalso

TEXTO = "Hoy vamos a ver tres trucos."  # 6 palabras


def _duracion_del_wav(ruta: Path) -> float:
    with wave.open(str(ruta), "rb") as archivo:
        assert archivo.getnchannels() == 1
        assert archivo.getsampwidth() == 2
        assert archivo.getframerate() == TASA_DE_MUESTREO
        return archivo.getnframes() / archivo.getframerate()


def test_escribe_un_wav_real_y_abrible(tmp_path: Path) -> None:
    """No es un archivo vacío: lo que viene después (FFmpeg, probes) lo abre (D4)."""
    destino = tmp_path / "bloque.wav"

    resultado = ProveedorDeVozFalso().sintetizar(TEXTO, destino)

    assert resultado.ruta == destino
    assert destino.exists()
    assert _duracion_del_wav(destino) == pytest.approx(resultado.duracion, abs=0.001)


def test_la_duracion_sale_del_ritmo_de_narracion(tmp_path: Path) -> None:
    resultado = ProveedorDeVozFalso().sintetizar(TEXTO, tmp_path / "a.wav")

    assert resultado.duracion == 6 / PALABRAS_POR_SEGUNDO


def test_la_duracion_es_proporcional_al_largo_del_texto(tmp_path: Path) -> None:
    proveedor = ProveedorDeVozFalso()

    corto = proveedor.sintetizar("una dos tres", tmp_path / "corto.wav")
    largo = proveedor.sintetizar("una dos tres cuatro cinco seis", tmp_path / "largo.wav")

    assert largo.duracion == pytest.approx(corto.duracion * 2)
    assert _duracion_del_wav(largo.ruta) > _duracion_del_wav(corto.ruta)


def test_un_ritmo_distinto_cambia_la_duracion(tmp_path: Path) -> None:
    resultado = ProveedorDeVozFalso(palabras_por_segundo=1.0).sintetizar(
        "una dos tres", tmp_path / "a.wav"
    )

    assert resultado.duracion == 3.0


def test_con_tiempos_devuelve_una_palabra_por_token(tmp_path: Path) -> None:
    resultado = ProveedorDeVozFalso().sintetizar(TEXTO, tmp_path / "a.wav")

    assert resultado.palabras is not None
    assert [palabra.texto for palabra in resultado.palabras] == TEXTO.split()
    assert resultado.palabras[0].inicio == 0.0
    assert resultado.palabras[-1].fin == pytest.approx(resultado.duracion)


def test_sin_tiempos_devuelve_none_pero_igual_escribe_el_audio(tmp_path: Path) -> None:
    """El camino "proveedor sin tiempos" tiene que poder ejercitarse (D4)."""
    destino = tmp_path / "a.wav"

    resultado = ProveedorDeVozFalso(con_tiempos=False).sintetizar(TEXTO, destino)

    assert resultado.palabras is None
    assert destino.exists()
    assert resultado.duracion > 0


def test_es_determinista(tmp_path: Path) -> None:
    proveedor = ProveedorDeVozFalso()

    primero = proveedor.sintetizar(TEXTO, tmp_path / "1.wav")
    segundo = proveedor.sintetizar(TEXTO, tmp_path / "2.wav")

    assert primero.duracion == segundo.duracion
    assert primero.palabras == segundo.palabras
    assert (tmp_path / "1.wav").read_bytes() == (tmp_path / "2.wav").read_bytes()


def test_cuenta_las_llamadas(tmp_path: Path) -> None:
    """El contador es el test seam de los tests de caché (D4)."""
    proveedor = ProveedorDeVozFalso()
    assert proveedor.llamadas == 0

    proveedor.sintetizar(TEXTO, tmp_path / "1.wav")
    proveedor.sintetizar(TEXTO, tmp_path / "2.wav")

    assert proveedor.llamadas == 2


def test_no_cuenta_una_llamada_con_texto_invalido(tmp_path: Path) -> None:
    proveedor = ProveedorDeVozFalso()

    with pytest.raises(ErrorDeUsuario):
        proveedor.sintetizar("", tmp_path / "a.wav")

    assert proveedor.llamadas == 0


def test_crea_la_carpeta_del_destino(tmp_path: Path) -> None:
    destino = tmp_path / "audio" / "voz" / "a.wav"

    ProveedorDeVozFalso().sintetizar(TEXTO, destino)

    assert destino.exists()


def test_el_identificador_refleja_los_parametros_que_cambian_el_audio() -> None:
    base = ProveedorDeVozFalso().identificador

    assert base != ProveedorDeVozFalso(con_tiempos=False).identificador
    assert base != ProveedorDeVozFalso(palabras_por_segundo=3.0).identificador
    assert base == ProveedorDeVozFalso().identificador
    assert base.startswith("falso:")
