"""Fixtures compartidas para los tests de `kota` (no aplica a `caracterizacion_boceto/`).

`kota_datos_tmp` redirige `KOTA_DATOS` a una carpeta temporal para que ningún
test de `rutas`/`archivos`/`esquema`/`proyecto` toque la raíz de datos real
del usuario. No es autouse a propósito: el test que verifica el default por
sistema operativo necesita la variable *ausente*, no apuntando a un tmp_path.
"""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def kota_datos_tmp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Setea `KOTA_DATOS` a una carpeta temporal aislada para el test."""
    monkeypatch.setenv("KOTA_DATOS", str(tmp_path))
    return tmp_path
