"""Tests de `kota.providers.azure_tts`: armado del SSML, tiempos y errores tipados.

**Ningún test de este archivo hace red ni necesita el SDK de Azure instalado**: el
módulo `azure.cognitiveservices.speech` se inyecta como un doble por el
constructor, igual que en `test_proveedor_de_voz_edge.py` (D5 de
`core-voz-enchufable`). Las credenciales también se pasan explícitas, así que el
`secretos.json` real del usuario nunca se toca — salvo en el test de "sin clave",
que usa `kota_datos_tmp` para garantizar que no hay ninguna clave guardada.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from kota.core.errores import ErrorDeSistema, ErrorDeUsuario
from kota.providers import azure_tts as modulo_azure
from kota.providers.azure_tts import (
    FORMATO_DE_AUDIO,
    TAMANO_MINIMO_DE_AUDIO,
    ProveedorDeVozAzure,
)

AUDIO = b"\x00" * (TAMANO_MINIMO_DE_AUDIO + 200)
_SIN_PASAR = object()
"""Centinela: detecta que el proveedor se olvide de pasar `audio_config`."""


def _evento(texto: str, ticks: int, segundos: float, tipo: str = "Word") -> SimpleNamespace:
    """Un `SpeechSynthesisWordBoundary` como lo manda el SDK de Python.

    `audio_offset` en ticks de 100 ns, `duration` como `timedelta`.
    """
    return SimpleNamespace(
        text=texto,
        audio_offset=ticks,
        duration=timedelta(seconds=segundos),
        boundary_type=SimpleNamespace(name=tipo),
    )


def _sdk_doble(
    *,
    eventos: list[Any] | None = None,
    audio: bytes = AUDIO,
    duracion: float | None = 1.2,
    error_code: str | None = None,
    explota: Exception | None = None,
) -> tuple[Any, dict[str, Any]]:
    """Devuelve (doble del SDK de Azure Speech, registro de cómo se lo llamó)."""
    registro: dict[str, Any] = {}
    completado = object()
    cancelado = object()

    if error_code is None:
        resultado = SimpleNamespace(
            reason=completado,
            audio_data=audio,
            audio_duration=None if duracion is None else timedelta(seconds=duracion),
            cancellation_details=None,
        )
    else:
        resultado = SimpleNamespace(
            reason=cancelado,
            audio_data=b"",
            audio_duration=None,
            cancellation_details=SimpleNamespace(
                error_code=SimpleNamespace(name=error_code),
                error_details="detalle técnico del servicio",
            ),
        )

    class Configuracion:
        def __init__(self, subscription: str | None = None, region: str | None = None) -> None:
            registro.update(clave=subscription, region=region)

        def set_speech_synthesis_output_format(self, formato: object) -> None:
            registro["formato"] = formato

    class Senal:
        """El "event signal" del SDK: solo sabe conectar handlers."""

        def __init__(self) -> None:
            self.manejadores: list[Any] = []

        def connect(self, manejador: Any) -> None:
            self.manejadores.append(manejador)

    class Sintetizador:
        def __init__(self, speech_config: object = None, audio_config: object = _SIN_PASAR) -> None:
            registro["audio_config"] = audio_config
            self.synthesis_word_boundary = Senal()

        def speak_ssml_async(self, ssml: str) -> Any:
            registro["ssml"] = ssml
            if explota is not None:
                raise explota
            for evento in eventos or []:
                for manejador in self.synthesis_word_boundary.manejadores:
                    manejador(evento)
            return SimpleNamespace(get=lambda: resultado)

    doble = SimpleNamespace(
        SpeechConfig=Configuracion,
        SpeechSynthesizer=Sintetizador,
        SpeechSynthesisOutputFormat=SimpleNamespace(**{FORMATO_DE_AUDIO: "mp3-24khz"}),
        ResultReason=SimpleNamespace(SynthesizingAudioCompleted=completado, Canceled=cancelado),
    )
    return doble, registro


def _proveedor(doble: Any, **extra: Any) -> ProveedorDeVozAzure:
    return ProveedorDeVozAzure(clave="clave-de-prueba", region="brazilsouth", modulo=doble, **extra)


# --- Camino felíz: SSML, audio y tiempos -------------------------------------


def test_arma_el_ssml_con_voz_y_velocidad_y_devuelve_los_tiempos(tmp_path: Path) -> None:
    """El boundary de oración se descarta: solaparía ventanas con las palabras."""
    doble, registro = _sdk_doble(
        eventos=[
            _evento("hola", 0, 0.3),
            _evento("Hola mundo", 0, 0.75, tipo="Sentence"),
            _evento("mundo", 5_000_000, 0.25),
        ]
    )
    destino = tmp_path / "bloque.mp3"

    resultado = _proveedor(doble, voz="es-MX-JorgeNeural", velocidad=-10).sintetizar(
        "Hola mundo.", destino
    )

    assert registro["clave"] == "clave-de-prueba"
    assert registro["region"] == "brazilsouth"
    assert registro["formato"] == "mp3-24khz"
    assert registro["audio_config"] is None, "sin esto la síntesis suena en el parlante"
    assert '<voice name="es-MX-JorgeNeural">' in registro["ssml"]
    assert '<prosody rate="-10%">Hola mundo.</prosody>' in registro["ssml"]
    assert 'xml:lang="es-MX"' in registro["ssml"]
    assert destino.read_bytes() == AUDIO
    assert [(p.texto, p.inicio, p.fin) for p in resultado.palabras or []] == [
        ("Hola", 0.0, 0.3),
        ("mundo.", 0.5, 0.75),
    ]
    assert resultado.duracion == 1.2  # de `audio_duration`, no estimada


def test_el_texto_se_escapa_y_sin_tiempos_la_duracion_cae_a_la_estimacion(
    tmp_path: Path,
) -> None:
    doble, registro = _sdk_doble(eventos=[], duracion=None)

    resultado = _proveedor(doble).sintetizar("3 < 5 & punto", tmp_path / "a.mp3")

    assert "3 &lt; 5 &amp; punto" in registro["ssml"]
    assert resultado.palabras is None
    assert resultado.duracion == pytest.approx(5 / 2.5)  # 5 tokens / PALABRAS_POR_SEGUNDO


def test_el_identificador_no_filtra_la_clave_y_el_sdk_no_se_importa_al_cargar() -> None:
    proveedor = ProveedorDeVozAzure(voz="es-AR-ElenaNeural", velocidad=20, clave="secreta")

    assert proveedor.identificador == "azure-tts:es-AR-ElenaNeural:+20%"
    assert proveedor.extension_de_audio == ".mp3"
    assert not hasattr(modulo_azure, "azure"), "el import del SDK tiene que ser perezoso"


# --- Errores tipados ---------------------------------------------------------


def test_sin_clave_configurada_es_un_error_de_usuario_accionable(
    tmp_path: Path, kota_datos_tmp: Path
) -> None:
    """Y ni siquiera llega al SDK: el mensaje útil es "configurá tu clave"."""
    doble, registro = _sdk_doble(eventos=[])

    with pytest.raises(ErrorDeUsuario) as error:
        ProveedorDeVozAzure(modulo=doble).sintetizar("Hola.", tmp_path / "a.mp3")

    assert error.value.codigo == "azure_speech_sin_clave"
    assert "Azure" in error.value.mensaje
    assert registro == {}


@pytest.mark.parametrize(
    ("error_code", "tipo", "codigo"),
    [
        ("AuthenticationFailure", ErrorDeUsuario, "azure_speech_clave_invalida"),
        ("Forbidden", ErrorDeUsuario, "azure_speech_clave_invalida"),
        ("TooManyRequests", ErrorDeSistema, "voz_cuota_agotada"),
        ("ServiceUnavailable", ErrorDeSistema, "voz_no_disponible"),
    ],
)
def test_una_cancelacion_del_servicio_se_traduce_al_error_que_corresponde(
    tmp_path: Path, error_code: str, tipo: type[Exception], codigo: str
) -> None:
    """El SDK no levanta excepción: devuelve un resultado cancelado (401/403/429/5xx)."""
    doble, _ = _sdk_doble(error_code=error_code)

    with pytest.raises(tipo) as error:
        _proveedor(doble).sintetizar("Hola.", tmp_path / "a.mp3")

    assert error.value.codigo == codigo  # type: ignore[attr-defined]
    assert "detalle técnico" not in error.value.mensaje  # type: ignore[attr-defined]


def test_una_excepcion_del_sdk_es_error_de_sistema_con_la_causa_encadenada(
    tmp_path: Path,
) -> None:
    original = ConnectionResetError("se cortó")
    doble, _ = _sdk_doble(explota=original)

    with pytest.raises(ErrorDeSistema) as error:
        _proveedor(doble).sintetizar("Hola.", tmp_path / "a.mp3")

    assert error.value.codigo == "voz_no_disponible"
    assert error.value.__cause__ is original


def test_un_audio_sospechosamente_chico_es_error_de_sistema(tmp_path: Path) -> None:
    doble, _ = _sdk_doble(eventos=[_evento("hola", 0, 0.3)], audio=b"\x00" * 10)

    with pytest.raises(ErrorDeSistema) as error:
        _proveedor(doble).sintetizar("Hola.", tmp_path / "a.mp3")

    assert error.value.codigo == "voz_sin_audio"
