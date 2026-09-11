"""Tests de `kota.core.secretos`: round-trip, archivo ausente y archivo corrupto.

Todos usan la fixture `kota_datos_tmp`, así que el `secretos.json` real del
usuario nunca se lee ni se escribe.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from kota.core.rutas import archivo_de_secretos
from kota.core.secretos import guardar_secreto, obtener_secreto


def test_guardar_y_releer_devuelve_lo_mismo_y_conserva_los_otros_secretos(
    kota_datos_tmp: Path,
) -> None:
    guardar_secreto("azure_speech_key", "abc123")
    guardar_secreto("azure_speech_region", "brazilsouth")

    assert obtener_secreto("azure_speech_key") == "abc123"
    assert obtener_secreto("azure_speech_region") == "brazilsouth"
    assert archivo_de_secretos().parent == kota_datos_tmp


def test_sin_archivo_de_secretos_la_respuesta_es_none(kota_datos_tmp: Path) -> None:
    """El caso de la primera vez: `None`, sin excepción y sin crear el archivo."""
    assert obtener_secreto("azure_speech_key") is None
    assert not archivo_de_secretos().exists()


def test_un_archivo_corrupto_es_none_con_warning(
    kota_datos_tmp: Path, caplog: pytest.LogCaptureFixture
) -> None:
    archivo_de_secretos().write_text("{esto no es json", encoding="utf-8")

    with caplog.at_level(logging.WARNING):
        assert obtener_secreto("azure_speech_key") is None

    assert "JSON inválido" in caplog.text
