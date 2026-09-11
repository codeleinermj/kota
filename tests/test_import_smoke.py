"""Smoke test: el paquete y sus subpaquetes son importables, y sin ciclos."""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

import kota

RAIZ_DEL_NUCLEO = Path(kota.__file__).parent / "core"

DEPENDENCIAS_PERMITIDAS = {
    # `esquema` es la base: no puede importar nada que dependa de él, o habría ciclo.
    "esquema": {"errores"},
    # Las tres capas puras solo conocen el modelo, los errores y el logging.
    "guion": {"esquema", "errores", "registro"},
    "imagenes": {"esquema", "errores", "registro"},
    "pedido": {"esquema", "errores", "registro"},
    # `escenas` es la única capa que orquesta las puras sobre un `Proyecto`.
    # No importa `proyecto`: escribir el JSON es tarea del llamador.
    "escenas": {"esquema", "errores", "registro", "guion", "imagenes", "pedido"},
}


def _modulos_de_kota_importados(ruta: Path) -> set[str]:
    """Nombres de módulos de `kota.core` que importa el archivo `ruta`."""
    arbol = ast.parse(ruta.read_text(encoding="utf-8"))
    modulos: set[str] = set()
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.ImportFrom) and (nodo.module or "").startswith("kota."):
            modulos.add((nodo.module or "").rsplit(".", 1)[-1])
        elif isinstance(nodo, ast.Import):
            modulos.update(
                alias.name.rsplit(".", 1)[-1]
                for alias in nodo.names
                if alias.name.startswith("kota.")
            )
    return modulos


def test_import_kota() -> None:
    assert kota.__name__ == "kota"


def test_import_subpaquetes() -> None:
    for nombre in ("core", "estilos", "providers", "api", "web"):
        modulo = importlib.import_module(f"kota.{nombre}")
        assert modulo.__name__ == f"kota.{nombre}"


@pytest.mark.parametrize(("modulo", "permitidos"), sorted(DEPENDENCIAS_PERMITIDAS.items()))
def test_el_nucleo_no_tiene_imports_circulares(modulo: str, permitidos: set[str]) -> None:
    importados = _modulos_de_kota_importados(RAIZ_DEL_NUCLEO / f"{modulo}.py")

    assert importados <= permitidos
