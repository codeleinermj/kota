"""Smoke test: el paquete y sus subpaquetes son importables."""

import importlib

import kota


def test_import_kota() -> None:
    assert kota.__name__ == "kota"


def test_import_subpaquetes() -> None:
    for nombre in ("core", "estilos", "providers", "api", "web"):
        modulo = importlib.import_module(f"kota.{nombre}")
        assert modulo.__name__ == f"kota.{nombre}"
