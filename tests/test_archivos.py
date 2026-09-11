"""Tests de `kota.core.archivos`: escritura atómica de JSON y lectura tipada."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from kota.core import archivos
from kota.core.errores import ErrorDeSistema, ErrorDeUsuario


def test_escribir_json_atomico_escribe_el_contenido(tmp_path: Path) -> None:
    ruta = tmp_path / "datos.json"

    archivos.escribir_json_atomico(ruta, {"a": 1, "b": "texto"})

    assert json.loads(ruta.read_text(encoding="utf-8")) == {"a": 1, "b": "texto"}


def test_escribir_json_atomico_no_deja_tmp_huerfano(tmp_path: Path) -> None:
    ruta = tmp_path / "datos.json"

    archivos.escribir_json_atomico(ruta, {"a": 1})

    assert list(tmp_path.glob(".*.tmp")) == []


def test_escribir_json_atomico_sobre_archivo_existente_lo_reemplaza(tmp_path: Path) -> None:
    ruta = tmp_path / "datos.json"
    archivos.escribir_json_atomico(ruta, {"version": 1})

    archivos.escribir_json_atomico(ruta, {"version": 2})

    assert json.loads(ruta.read_text(encoding="utf-8")) == {"version": 2}
    assert list(tmp_path.glob(".*.tmp")) == []


def test_escribir_json_atomico_falla_no_toca_el_original_ni_deja_tmp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ruta = tmp_path / "datos.json"
    ruta.write_text('{"version": "original"}', encoding="utf-8")

    def _replace_falla(*_args: object, **_kwargs: object) -> None:
        raise OSError("disco lleno")

    monkeypatch.setattr(archivos.os, "replace", _replace_falla)

    with pytest.raises(ErrorDeSistema) as excepcion:
        archivos.escribir_json_atomico(ruta, {"version": "nueva"})

    assert excepcion.value.codigo == "escritura_fallida"
    assert ruta.read_text(encoding="utf-8") == '{"version": "original"}'
    assert list(tmp_path.glob(".*.tmp")) == []


def test_leer_json_lee_contenido_valido(tmp_path: Path) -> None:
    ruta = tmp_path / "datos.json"
    ruta.write_text('{"a": 1}', encoding="utf-8")

    assert archivos.leer_json(ruta) == {"a": 1}


def test_leer_json_archivo_inexistente_levanta_error_de_sistema(tmp_path: Path) -> None:
    with pytest.raises(ErrorDeSistema) as excepcion:
        archivos.leer_json(tmp_path / "no-existe.json")

    assert excepcion.value.codigo == "lectura_fallida"


def test_leer_json_contenido_invalido_levanta_error_de_usuario(tmp_path: Path) -> None:
    ruta = tmp_path / "corrupto.json"
    ruta.write_text("{esto no es json", encoding="utf-8")

    with pytest.raises(ErrorDeUsuario) as excepcion:
        archivos.leer_json(ruta)

    assert excepcion.value.codigo == "json_invalido"
