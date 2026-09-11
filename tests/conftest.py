"""Fixtures compartidas para los tests de `kota` (no aplica a `caracterizacion_boceto/`).

`kota_datos_tmp` redirige `KOTA_DATOS` a una carpeta temporal para que ningún
test de `rutas`/`archivos`/`esquema`/`proyecto` toque la raíz de datos real
del usuario. No es autouse a propósito: el test que verifica el default por
sistema operativo necesita la variable *ausente*, no apuntando a un tmp_path.

`proyecto_v1_json` devuelve el texto crudo de `tests/fixtures/proyecto_v1.json`
(un `proyecto.json` v1 real). Se comparte entre `test_esquema.py` (que ejercita
la migración sobre el dict) y `test_nucleo_proyecto.py` (que lo escribe en disco
y verifica el backup), para que los dos prueben contra el *mismo* archivo.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

RUTA_FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def kota_datos_tmp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Setea `KOTA_DATOS` a una carpeta temporal aislada para el test."""
    monkeypatch.setenv("KOTA_DATOS", str(tmp_path))
    return tmp_path


@pytest.fixture
def proyecto_v1_json() -> str:
    """Texto crudo de un `proyecto.json` v1 real (fixture de migración)."""
    return (RUTA_FIXTURES / "proyecto_v1.json").read_text(encoding="utf-8")


@pytest.fixture
def proyecto_v1_datos(proyecto_v1_json: str) -> dict[str, Any]:
    """El mismo `proyecto.json` v1, ya parseado."""
    return json.loads(proyecto_v1_json)
