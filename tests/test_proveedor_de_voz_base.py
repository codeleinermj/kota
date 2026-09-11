"""Tests de `kota.providers.base`: el contrato de voz y sus modelos.

Requisito 1 de la propuesta de `core-voz-enchufable`. Incluye el test de
conformidad del proveedor falso con el ABC y los guards de la interfaz que
hacen cumplir D1: la firma de `sintetizar` no sabe de escenas.
"""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest
from pydantic import ValidationError

from kota.core.errores import ErrorDeSistema, ErrorDeUsuario
from kota.providers import base
from kota.providers.base import (
    PalabraConTiempo,
    ProveedorDeVoz,
    ResultadoSintesis,
    validar_texto,
)
from kota.providers.falso import ProveedorDeVozFalso

RUTA_DE_BASE = Path(base.__file__)


# --- Conformidad con el contrato ---------------------------------------------


def test_el_proveedor_falso_cumple_el_contrato() -> None:
    proveedor = ProveedorDeVozFalso()

    assert isinstance(proveedor, ProveedorDeVoz)
    assert isinstance(proveedor.identificador, str) and proveedor.identificador
    assert proveedor.extension_de_audio == ".wav"
    assert callable(proveedor.sintetizar)


def test_una_subclase_sin_sintetizar_no_se_puede_instanciar() -> None:
    """El ABC falla al instanciar, no recién cuando alguien la llama (D3)."""

    class SinSintetizar(ProveedorDeVoz):
        @property
        def identificador(self) -> str:
            return "incompleto"

    with pytest.raises(TypeError):
        SinSintetizar()  # type: ignore[abstract]


def test_una_subclase_sin_identificador_no_se_puede_instanciar() -> None:
    """`identificador` es abstracto para que nadie lo herede por descuido (D3)."""

    class SinIdentificador(ProveedorDeVoz):
        def sintetizar(self, texto: str, destino: Path) -> ResultadoSintesis:
            raise NotImplementedError

    with pytest.raises(TypeError):
        SinIdentificador()  # type: ignore[abstract]


def test_la_firma_de_sintetizar_es_agnostica_de_la_granularidad() -> None:
    """D1: texto + destino, nada más. Ningún parámetro habla de escenas."""
    parametros = list(inspect.signature(ProveedorDeVoz.sintetizar).parameters)

    assert parametros == ["self", "texto", "destino"]


def test_base_no_conoce_el_dominio_de_escenas() -> None:
    """El contrato no importa `esquema`/`guion`/`escenas` ni los menciona (D1)."""
    fuente = RUTA_DE_BASE.read_text(encoding="utf-8")

    for prohibido in ("kota.core.esquema", "kota.core.guion", "kota.core.escenas"):
        assert prohibido not in fuente


# --- Validación del texto de entrada -----------------------------------------


@pytest.mark.parametrize("texto", ["", "   ", "\n\t", None, 7])
def test_validar_texto_rechaza_lo_que_no_es_texto_util(texto: object) -> None:
    with pytest.raises(ErrorDeUsuario) as error:
        validar_texto(texto)

    assert error.value.codigo == "texto_de_voz_vacio"


def test_validar_texto_devuelve_el_texto_tal_cual() -> None:
    assert validar_texto("  Hola mundo.  ") == "  Hola mundo.  "


def test_sintetizar_texto_vacio_levanta_error_de_usuario(tmp_path: Path) -> None:
    with pytest.raises(ErrorDeUsuario) as error:
        ProveedorDeVozFalso().sintetizar("   ", tmp_path / "a.wav")

    assert error.value.codigo == "texto_de_voz_vacio"


# --- `PalabraConTiempo` ------------------------------------------------------


def test_palabra_con_tiempo_valida() -> None:
    palabra = PalabraConTiempo(texto="Hola,", inicio=0.0, fin=0.3)

    assert (palabra.texto, palabra.inicio, palabra.fin) == ("Hola,", 0.0, 0.3)


@pytest.mark.parametrize("texto", ["", "   ", None])
def test_palabra_sin_texto_es_error_de_sistema(texto: object) -> None:
    with pytest.raises(ErrorDeSistema) as error:
        PalabraConTiempo(texto=texto, inicio=0.0, fin=0.1)

    assert error.value.codigo == "palabra_sin_texto"


@pytest.mark.parametrize(("inicio", "fin"), [(-0.1, 0.5), (1.0, 0.5), (-1.0, -2.0)])
def test_tiempos_inconsistentes_son_error_de_sistema(inicio: float, fin: float) -> None:
    with pytest.raises(ErrorDeSistema) as error:
        PalabraConTiempo(texto="hola", inicio=inicio, fin=fin)

    assert error.value.codigo == "tiempos_de_palabra_invalidos"


def test_una_palabra_instantanea_es_valida() -> None:
    """`fin == inicio` se acepta: el redondeo a milisegundos puede producirlo."""
    assert PalabraConTiempo(texto="a", inicio=1.0, fin=1.0).fin == 1.0


def test_palabra_con_campo_desconocido_se_rechaza() -> None:
    with pytest.raises(ValidationError):
        PalabraConTiempo(texto="hola", inicio=0.0, fin=0.1, confianza=0.9)


# --- `ResultadoSintesis` -----------------------------------------------------


def test_resultado_sin_tiempos_usa_none(tmp_path: Path) -> None:
    resultado = ResultadoSintesis(ruta=tmp_path / "a.wav", duracion=1.5)

    assert resultado.palabras is None


@pytest.mark.parametrize("duracion", [0.0, -1.0])
def test_duracion_no_positiva_es_error_de_sistema(tmp_path: Path, duracion: float) -> None:
    with pytest.raises(ErrorDeSistema) as error:
        ResultadoSintesis(ruta=tmp_path / "a.wav", duracion=duracion)

    assert error.value.codigo == "duracion_de_audio_invalida"


def test_lista_de_palabras_vacia_se_rechaza(tmp_path: Path) -> None:
    """La ausencia de tiempos se expresa SOLO con `None` (D2)."""
    with pytest.raises(ErrorDeSistema) as error:
        ResultadoSintesis(ruta=tmp_path / "a.wav", duracion=1.0, palabras=[])

    assert error.value.codigo == "palabras_vacias"


def test_resultado_con_campo_desconocido_se_rechaza(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        ResultadoSintesis(ruta=tmp_path / "a.wav", duracion=1.0, formato="mp3")
