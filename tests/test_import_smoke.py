"""Smoke test: el paquete y sus subpaquetes son importables, y sin ciclos."""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

import kota

RAIZ_DEL_NUCLEO = Path(kota.__file__).parent / "core"
RAIZ_DE_PROVEEDORES = Path(kota.__file__).parent / "providers"

DEPENDENCIAS_PERMITIDAS = {
    # `esquema` es la base: no puede importar nada que dependa de él, o habría ciclo.
    "esquema": {"errores"},
    # Las tres capas puras solo conocen el modelo, los errores y el logging.
    "guion": {"esquema", "errores", "registro"},
    "imagenes": {"esquema", "errores", "registro"},
    "pedido": {"esquema", "errores", "registro"},
    # El plan de render también es puro: no conoce a los proveedores de voz (las
    # palabras con tiempos entran como un `Protocol` estructural) ni a FFmpeg.
    "plan_de_render": {"esquema", "errores", "registro"},
    # `escenas` es la única capa que orquesta las puras sobre un `Proyecto`.
    # No importa `proyecto`: escribir el JSON es tarea del llamador.
    "escenas": {"esquema", "errores", "registro", "guion", "imagenes", "pedido"},
}

DEPENDENCIAS_PERMITIDAS_DE_PROVEEDORES = {
    # El contrato de voz solo conoce los errores tipados: no sabe de dominio.
    "base": {"errores"},
    # Los tiempos aproximados reusan el ritmo de narración de la heurística de
    # división (misma magnitud física; duplicarla la dejaría driftear).
    "tiempos": {"base", "guion"},
    "falso": {"base", "tiempos", "errores", "registro", "guion"},
    "edge_tts": {"base", "tiempos", "errores", "registro"},
    # La caché resuelve su ubicación con `rutas` y escribe con `archivos`.
    "cache": {"base", "archivos", "errores", "registro", "rutas"},
    # El catálogo de voces cachea con el mismo patrón que la caché de audio,
    # pero no sabe nada del contrato `ProveedorDeVoz`: es un catálogo, no un
    # proveedor.
    "catalogo_voces": {"archivos", "registro", "rutas"},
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


@pytest.mark.parametrize(
    ("modulo", "permitidos"), sorted(DEPENDENCIAS_PERMITIDAS_DE_PROVEEDORES.items())
)
def test_los_proveedores_solo_dependen_de_lo_declarado(modulo: str, permitidos: set[str]) -> None:
    """La flecha va de `providers` a `core`, nunca al revés, y lo mínimo posible."""
    importados = _modulos_de_kota_importados(RAIZ_DE_PROVEEDORES / f"{modulo}.py")

    assert importados <= permitidos


def test_el_nucleo_no_importa_proveedores() -> None:
    """Ningún módulo de `kota.core` conoce a `kota.providers` (se podría borrar entero)."""
    for archivo in RAIZ_DEL_NUCLEO.glob("*.py"):
        assert "kota.providers" not in archivo.read_text(encoding="utf-8")
