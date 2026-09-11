"""Permite invocar la CLI con ``python -m kota``.

Es el punto de entrada equivalente al script ``kota`` que declara
``pyproject.toml`` (``[project.scripts]``): los dos llaman a
:func:`kota.cli.main`. Este existe además del script porque durante el
desarrollo (y en ``Crear video.bat``) se usa el Python del entorno virtual
directamente, sin depender de que el script esté en el ``PATH``.
"""

from __future__ import annotations

from kota.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
