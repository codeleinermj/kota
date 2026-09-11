"""Raíz de datos de usuario de Kota: configurable, nunca derivada del código.

Decisión de diseño (change ``core-proyecto-y-esquema``, D1/D2 en la propuesta)
-------------------------------------------------------------------------------
El boceto (``videofacil/motor/proyecto.py``) resolvía su raíz de datos como
``Path(__file__).resolve().parent.parent`` — los proyectos del usuario vivían
al lado del código. Reinstalar o mover el repo se llevaba los datos; un
empaquetado con PyInstaller los metía en una carpeta de solo lectura.

:func:`raiz_de_datos` resuelve, **en cada llamada** (nunca en una constante de
módulo), en este orden:

1. ``KOTA_DATOS`` si está seteada y no es vacía/blanco (con ``expanduser()``
   para aceptar rutas como ``~/kota``).
2. La carpeta de datos de usuario del sistema operativo:
   Windows ``%LOCALAPPDATA%\\Kota`` (con fallback a ``~/AppData/Local/Kota``
   si la variable de entorno no existe), macOS
   ``~/Library/Application Support/Kota``, resto (Linux/CI)
   ``$XDG_DATA_HOME/kota`` o ``~/.local/share/kota``.

No se usa ``platformdirs``: Kota necesita un único directorio de datos, no el
set completo (config/cache/state/log) que expone esa librería. Si en el
futuro hace falta un directorio de caché o de config por separado, se puede
reemplazar la resolución interna sin cambiar esta API pública.

Resolver en cada llamada (en vez de cachear en un ``Path`` a nivel módulo) es
lo que permite testear con ``monkeypatch.setenv("KOTA_DATOS", tmp_path)`` sin
recargar módulos.

Gotcha: ``KOTA_DATOS=""`` (o solo espacios) se trata como **no seteada**, no
como "la raíz es el directorio actual" — un ``set KOTA_DATOS=`` vacío en un
``.bat`` no debe terminar escribiendo proyectos en ``C:\\``.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_NOMBRE_APP = "Kota"
_NOMBRE_APP_XDG = "kota"
_NOMBRE_ARCHIVO_SECRETOS = "secretos.json"
_NOMBRE_CARPETA_PROYECTOS = "proyectos"


def raiz_de_datos() -> Path:
    """Devuelve la raíz de datos de usuario, resuelta en esta llamada.

    Nunca se cachea: cada invocación vuelve a leer ``os.environ`` y
    ``sys.platform``, así que reflejar un cambio de entorno (o, en tests,
    un ``monkeypatch``) no requiere recargar ningún módulo.
    """
    variable = os.environ.get("KOTA_DATOS", "")
    if variable.strip():
        return Path(variable).expanduser()
    return _raiz_por_defecto_del_so()


def _raiz_por_defecto_del_so() -> Path:
    """Carpeta de datos de usuario por defecto, según el sistema operativo."""
    if sys.platform == "win32":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            return Path(local_app_data) / _NOMBRE_APP
        return Path.home() / "AppData" / "Local" / _NOMBRE_APP
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / _NOMBRE_APP
    xdg_data_home = os.environ.get("XDG_DATA_HOME")
    if xdg_data_home:
        return Path(xdg_data_home) / _NOMBRE_APP_XDG
    return Path.home() / ".local" / "share" / _NOMBRE_APP_XDG


def carpeta_de_proyectos() -> Path:
    """Carpeta donde vive cada proyecto (una subcarpeta por id, bajo la raíz)."""
    return raiz_de_datos() / _NOMBRE_CARPETA_PROYECTOS


def archivo_de_secretos() -> Path:
    """Ruta del archivo de secretos.

    Vive dentro de la raíz de datos (por default, fuera del árbol del
    repositorio) para que ningún ``git add .`` pueda alcanzarlo. Este módulo
    solo define la ruta; no lee ni escribe secretos.
    """
    return raiz_de_datos() / _NOMBRE_ARCHIVO_SECRETOS
