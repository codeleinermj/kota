"""Tests de caracterización de `videofacil/motor/proyecto.py` (el boceto, no `kota`).

Congelan la validación de `carpeta(pid)`: es la única barrera contra path traversal
del boceto (un `pid` que no matchea el regex nunca llega a construirse en un `Path`).
Es importante que el port a `kota` mantenga (como mínimo) esta misma validación.
"""

import pytest
from motor import proyecto


def test_carpeta_acepta_id_hexadecimal_de_8_caracteres() -> None:
    """Un id de exactamente 8 caracteres hex (minúsculas) es válido."""
    ruta = proyecto.carpeta("a1b2c3d4")
    assert ruta == proyecto.BASE / "a1b2c3d4"


@pytest.mark.parametrize(
    "pid",
    [
        "../etc",  # intento de path traversal
        "../../etc/passwd",  # idem, más agresivo
        "a1b2c3d",  # 7 caracteres: corto
        "a1b2c3d45",  # 9 caracteres: largo
        "ZZZZZZZZ",  # 8 caracteres pero no son hex (mayúsculas fuera de rango)
        "a1b2c3dg",  # 8 caracteres, la 'g' no es hex
        "",  # vacío
        None,  # ausente
    ],
)
def test_carpeta_rechaza_ids_invalidos(pid) -> None:
    """Cualquier id que no matchee exactamente `[0-9a-f]{8}` levanta ValueError."""
    with pytest.raises(ValueError, match="Proyecto inválido"):
        proyecto.carpeta(pid)
