"""Tests de `kota.providers.cache`: no pagar dos veces por el mismo bloque de texto.

Requisitos 5 y 6 de la propuesta de `core-voz-enchufable`. Se usa el proveedor
falso y su contador `llamadas` como evidencia de si hubo síntesis real.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from kota.core.rutas import carpeta_de_cache_de_voz
from kota.providers import cache as modulo_cache
from kota.providers.cache import LARGO_DE_CLAVE, clave_de_bloque, sintetizar_con_cache
from kota.providers.falso import ProveedorDeVozFalso

TEXTO = "Hoy vamos a ver tres trucos."
OTRO_TEXTO = "El primero es el más simple."


def _archivos_de_audio(proyecto: Path) -> list[Path]:
    return sorted(carpeta_de_cache_de_voz(proyecto).glob("*.wav"))


# --- Requisito 5: la caché ---------------------------------------------------


def test_la_segunda_llamada_no_vuelve_a_sintetizar(tmp_path: Path) -> None:
    proveedor = ProveedorDeVozFalso()

    primero = sintetizar_con_cache(proveedor, TEXTO, carpeta_del_proyecto=tmp_path)
    segundo = sintetizar_con_cache(proveedor, TEXTO, carpeta_del_proyecto=tmp_path)

    assert proveedor.llamadas == 1
    assert segundo.ruta == primero.ruta
    assert segundo.duracion == primero.duracion
    assert segundo.palabras == primero.palabras


def test_otro_proveedor_igual_tambien_encuentra_la_entrada(tmp_path: Path) -> None:
    """La clave depende del `identificador`, no de la instancia que sintetizó."""
    sintetizar_con_cache(ProveedorDeVozFalso(), TEXTO, carpeta_del_proyecto=tmp_path)

    otro = ProveedorDeVozFalso()
    sintetizar_con_cache(otro, TEXTO, carpeta_del_proyecto=tmp_path)

    assert otro.llamadas == 0


def test_cambiar_el_texto_dispara_una_sintesis_nueva(tmp_path: Path) -> None:
    proveedor = ProveedorDeVozFalso()

    sintetizar_con_cache(proveedor, TEXTO, carpeta_del_proyecto=tmp_path)
    sintetizar_con_cache(proveedor, OTRO_TEXTO, carpeta_del_proyecto=tmp_path)

    assert proveedor.llamadas == 2
    assert len(_archivos_de_audio(tmp_path)) == 2


@pytest.mark.parametrize(
    "otro_proveedor",
    [
        ProveedorDeVozFalso(con_tiempos=False),
        ProveedorDeVozFalso(palabras_por_segundo=3.0),
    ],
)
def test_cambiar_un_parametro_del_proveedor_dispara_una_sintesis_nueva(
    tmp_path: Path, otro_proveedor: ProveedorDeVozFalso
) -> None:
    sintetizar_con_cache(ProveedorDeVozFalso(), TEXTO, carpeta_del_proyecto=tmp_path)

    sintetizar_con_cache(otro_proveedor, TEXTO, carpeta_del_proyecto=tmp_path)

    assert otro_proveedor.llamadas == 1
    assert len(_archivos_de_audio(tmp_path)) == 2


def test_la_ausencia_de_tiempos_sobrevive_el_viaje_por_json(tmp_path: Path) -> None:
    """`None` tiene que seguir siendo `None` al leerse de la caché (D2)."""
    proveedor = ProveedorDeVozFalso(con_tiempos=False)

    sintetizar_con_cache(proveedor, TEXTO, carpeta_del_proyecto=tmp_path)
    segundo = sintetizar_con_cache(proveedor, TEXTO, carpeta_del_proyecto=tmp_path)

    assert proveedor.llamadas == 1
    assert segundo.palabras is None


def test_los_tiempos_sobreviven_el_viaje_por_json(tmp_path: Path) -> None:
    proveedor = ProveedorDeVozFalso()

    primero = sintetizar_con_cache(proveedor, TEXTO, carpeta_del_proyecto=tmp_path)
    segundo = sintetizar_con_cache(proveedor, TEXTO, carpeta_del_proyecto=tmp_path)

    assert segundo.palabras == primero.palabras
    assert segundo.palabras is not None
    assert [palabra.texto for palabra in segundo.palabras] == TEXTO.split()


def test_la_cache_vive_dentro_de_la_carpeta_del_proyecto(tmp_path: Path) -> None:
    resultado = sintetizar_con_cache(ProveedorDeVozFalso(), TEXTO, carpeta_del_proyecto=tmp_path)

    carpeta = carpeta_de_cache_de_voz(tmp_path)
    assert resultado.ruta.parent == carpeta
    assert resultado.ruta.name == f"{clave_de_bloque(TEXTO, 'falso:2.5:con-tiempos')}.wav"
    assert (carpeta / f"{resultado.ruta.stem}.json").exists()


def test_los_metadatos_guardan_el_texto_en_claro_para_inspeccion(tmp_path: Path) -> None:
    proveedor = ProveedorDeVozFalso()
    resultado = sintetizar_con_cache(proveedor, TEXTO, carpeta_del_proyecto=tmp_path)

    metadatos = json.loads(
        (resultado.ruta.parent / f"{resultado.ruta.stem}.json").read_text(encoding="utf-8")
    )

    assert metadatos["texto"] == TEXTO
    assert metadatos["identificador"] == proveedor.identificador
    assert metadatos["duracion"] == resultado.duracion
    assert len(metadatos["palabras"]) == len(TEXTO.split())


def test_metadatos_corruptos_se_rehacen_con_un_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    proveedor = ProveedorDeVozFalso()
    resultado = sintetizar_con_cache(proveedor, TEXTO, carpeta_del_proyecto=tmp_path)
    metadatos = resultado.ruta.parent / f"{resultado.ruta.stem}.json"
    metadatos.write_text("{esto no es json", encoding="utf-8")

    with caplog.at_level(logging.WARNING):
        segundo = sintetizar_con_cache(proveedor, TEXTO, carpeta_del_proyecto=tmp_path)

    assert proveedor.llamadas == 2
    assert segundo.duracion == resultado.duracion
    assert any("caché de voz" in mensaje for mensaje in caplog.messages)
    assert json.loads(metadatos.read_text(encoding="utf-8"))["texto"] == TEXTO


METADATOS_INVALIDOS = [
    '{"duracion": 1.0, "palabras": [{"texto": "", "inicio": 0, "fin": 1}]}',
    '{"palabras": null}',
    "[]",
]


@pytest.mark.parametrize("contenido", METADATOS_INVALIDOS)
def test_metadatos_invalidos_se_rehacen_sin_excepcion(tmp_path: Path, contenido: str) -> None:
    """Forma inesperada o valores que el modelo rechaza: se re-sintetiza, no se falla."""
    proveedor = ProveedorDeVozFalso()
    resultado = sintetizar_con_cache(proveedor, TEXTO, carpeta_del_proyecto=tmp_path)
    (resultado.ruta.parent / f"{resultado.ruta.stem}.json").write_text(contenido, encoding="utf-8")

    segundo = sintetizar_con_cache(proveedor, TEXTO, carpeta_del_proyecto=tmp_path)

    assert proveedor.llamadas == 2
    assert segundo.duracion == resultado.duracion


def test_si_falta_el_audio_se_vuelve_a_sintetizar(tmp_path: Path) -> None:
    proveedor = ProveedorDeVozFalso()
    resultado = sintetizar_con_cache(proveedor, TEXTO, carpeta_del_proyecto=tmp_path)
    resultado.ruta.unlink()

    sintetizar_con_cache(proveedor, TEXTO, carpeta_del_proyecto=tmp_path)

    assert proveedor.llamadas == 2
    assert resultado.ruta.exists()


def test_crea_la_carpeta_de_cache_si_no_existe(tmp_path: Path) -> None:
    proyecto = tmp_path / "proyecto-nuevo"

    sintetizar_con_cache(ProveedorDeVozFalso(), TEXTO, carpeta_del_proyecto=proyecto)

    assert carpeta_de_cache_de_voz(proyecto).is_dir()


def test_texto_vacio_no_toca_la_cache(tmp_path: Path) -> None:
    from kota.core.errores import ErrorDeUsuario

    with pytest.raises(ErrorDeUsuario):
        sintetizar_con_cache(ProveedorDeVozFalso(), "   ", carpeta_del_proyecto=tmp_path)

    assert not carpeta_de_cache_de_voz(tmp_path).exists()


# --- La clave ----------------------------------------------------------------


def test_la_clave_es_estable_y_corta() -> None:
    clave = clave_de_bloque(TEXTO, "falso:2.5:con-tiempos")

    assert clave == clave_de_bloque(TEXTO, "falso:2.5:con-tiempos")
    assert len(clave) == LARGO_DE_CLAVE
    assert all(caracter in "0123456789abcdef" for caracter in clave)


def test_la_clave_cambia_con_el_texto_y_con_el_proveedor() -> None:
    assert clave_de_bloque(TEXTO, "a") != clave_de_bloque(OTRO_TEXTO, "a")
    assert clave_de_bloque(TEXTO, "a") != clave_de_bloque(TEXTO, "b")


def test_la_clave_soporta_acentos_saltos_de_linea_y_emoji() -> None:
    clave = clave_de_bloque("¿Querés ver cómo?\nMirá esto 🎬", "falso")

    assert len(clave) == LARGO_DE_CLAVE


# --- Requisito 6: vocabulario agnóstico de la granularidad -------------------


def test_el_modulo_de_cache_no_habla_de_una_granularidad_concreta() -> None:
    """D7: la unidad es el bloque de texto, y eso se verifica, no se promete."""
    fuente = Path(modulo_cache.__file__).read_text(encoding="utf-8").lower()

    for prohibido in ("escena", "oracion", "oración", "parrafo", "párrafo"):
        assert prohibido not in fuente
