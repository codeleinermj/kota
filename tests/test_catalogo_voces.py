"""Tests de `kota.providers.catalogo_voces`: caché, TTL y resiliencia.

Pocos, apuntados al comportamiento que importa (ver el docstring del
módulo): usar la caché vigente sin pegarle a la red, refrescar cuando venció,
y no romper cuando no hay red ni caché.
"""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

from kota.core.rutas import archivo_de_cache_de_voces
from kota.providers import catalogo_voces

_VOCES_DE_PRUEBA = [
    {
        "ShortName": "es-AR-TomasNeural",
        "Locale": "es-AR",
        "FriendlyName": "Tomas",
        "Gender": "Male",
    },
    {
        "ShortName": "en-US-JennyNeural",
        "Locale": "en-US",
        "FriendlyName": "Jenny",
        "Gender": "Female",
    },
]


def _modulo_edge_tts_falso(voces=None, excepcion=None):
    """Un doble de `edge_tts` con `voices.list_voices()` async, sin red real."""

    async def list_voices():
        if excepcion is not None:
            raise excepcion
        return voces if voces is not None else []

    return SimpleNamespace(voices=SimpleNamespace(list_voices=list_voices))


def _escribir_cache(datos_obtenido_en: float, voces: list[dict]) -> None:
    ruta = archivo_de_cache_de_voces()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(
        json.dumps({"obtenido_en": datos_obtenido_en, "voces": voces}), encoding="utf-8"
    )


def test_sin_cache_pide_a_la_red_y_la_deja_escrita(kota_datos_tmp, monkeypatch):
    monkeypatch.setattr(
        catalogo_voces,
        "_importar_edge_tts",
        lambda: _modulo_edge_tts_falso(voces=_VOCES_DE_PRUEBA),
    )

    resultado = catalogo_voces.obtener_catalogo()

    assert [v.id for v in resultado] == ["en-US-JennyNeural", "es-AR-TomasNeural"]  # por locale
    assert archivo_de_cache_de_voces().is_file()


def test_cache_vigente_no_pide_a_la_red(kota_datos_tmp, monkeypatch):
    _escribir_cache(time.time(), _VOCES_DE_PRUEBA)
    llamadas = 0

    def _no_deberia_llamarse():
        nonlocal llamadas
        llamadas += 1
        return _modulo_edge_tts_falso(voces=[])

    monkeypatch.setattr(catalogo_voces, "_importar_edge_tts", _no_deberia_llamarse)

    resultado = catalogo_voces.obtener_catalogo()

    assert llamadas == 0
    assert len(resultado) == 2


def test_cache_vencida_refresca_desde_la_red(kota_datos_tmp, monkeypatch):
    hace_mucho = time.time() - catalogo_voces.TTL_SEGUNDOS - 1
    _escribir_cache(hace_mucho, [_VOCES_DE_PRUEBA[0]])
    monkeypatch.setattr(
        catalogo_voces,
        "_importar_edge_tts",
        lambda: _modulo_edge_tts_falso(voces=_VOCES_DE_PRUEBA),
    )

    resultado = catalogo_voces.obtener_catalogo()

    assert len(resultado) == 2  # la caché vieja tenía solo 1


def test_forzar_refresco_ignora_cache_vigente(kota_datos_tmp, monkeypatch):
    _escribir_cache(time.time(), [_VOCES_DE_PRUEBA[0]])
    monkeypatch.setattr(
        catalogo_voces,
        "_importar_edge_tts",
        lambda: _modulo_edge_tts_falso(voces=_VOCES_DE_PRUEBA),
    )

    resultado = catalogo_voces.obtener_catalogo(forzar_refresco=True)

    assert len(resultado) == 2


def test_si_falla_el_refresco_sirve_la_cache_vieja(kota_datos_tmp, monkeypatch):
    hace_mucho = time.time() - catalogo_voces.TTL_SEGUNDOS - 1
    _escribir_cache(hace_mucho, _VOCES_DE_PRUEBA)
    monkeypatch.setattr(
        catalogo_voces,
        "_importar_edge_tts",
        lambda: _modulo_edge_tts_falso(excepcion=RuntimeError("sin red (simulado)")),
    )

    resultado = catalogo_voces.obtener_catalogo()

    assert len(resultado) == 2  # sigue devolviendo la caché vencida, no revienta


def test_sin_cache_y_sin_red_devuelve_lista_vacia(kota_datos_tmp, monkeypatch):
    monkeypatch.setattr(catalogo_voces, "_importar_edge_tts", lambda: None)

    resultado = catalogo_voces.obtener_catalogo()

    assert resultado == []


def test_cache_corrupta_se_trata_como_ausente(kota_datos_tmp, monkeypatch):
    ruta = archivo_de_cache_de_voces()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text("esto no es json valido {{{", encoding="utf-8")
    monkeypatch.setattr(
        catalogo_voces,
        "_importar_edge_tts",
        lambda: _modulo_edge_tts_falso(voces=_VOCES_DE_PRUEBA),
    )

    resultado = catalogo_voces.obtener_catalogo()

    assert len(resultado) == 2
