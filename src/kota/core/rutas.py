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
_NOMBRE_CARPETA_AUDIO = "audio"
_NOMBRE_CARPETA_CACHE_DE_VOZ = "voz"
_NOMBRE_CARPETA_SONIDOS_GENERADOS = "sonidos_generados"
_NOMBRE_ARCHIVO_CACHE_DE_VOCES = "voces_edge.json"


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


def carpeta_de_cache_de_voz(carpeta_del_proyecto: Path) -> Path:
    """Carpeta de caché de audio de voz de un proyecto (``<proyecto>/audio/voz``).

    Pura: compone el ``Path`` y no crea nada en disco (la crea quien escribe).

    Decisión de diseño (change ``core-voz-enchufable``, D11 en la propuesta)
    -----------------------------------------------------------------------
    Recibe la **carpeta ya resuelta** y no un id de proyecto a propósito:
    validar un id es de :func:`kota.core.esquema.validar_id` y resolver la
    carpeta de un id es de :func:`kota.core.proyecto.carpeta_de_proyecto`. Si
    esta función aceptara un id tendría que validarlo (importando ``esquema``,
    que depende de ``errores``) o no validarlo, y sin validar sería una puerta
    de path traversal. Recibiendo la carpeta, este módulo sigue siendo
    composición pura de rutas sin un solo import de dominio.

    La caché va en una subcarpeta de ``audio/`` (que ``proyecto.crear()`` ya
    crea) y no directamente ahí, porque ``audio/`` va a tener más cosas —música,
    el audio final mezclado—: separarla es lo que hace que "borrar la caché" sea
    borrar una carpeta y no seleccionar archivos por nombre de hash.

    Gotcha aceptado a conciencia: el literal ``"audio"`` queda en dos lugares
    (acá y en ``_SUBCARPETAS`` de :mod:`kota.core.proyecto`). Unificarlo
    obligaba a modificar ``proyecto.py``, que este change prefiere dejar
    intacto; si aparece un tercer lugar, corresponde centralizar los nombres de
    subcarpeta acá y que ``proyecto.py`` los consuma.
    """
    return Path(carpeta_del_proyecto) / _NOMBRE_CARPETA_AUDIO / _NOMBRE_CARPETA_CACHE_DE_VOZ


def carpeta_de_sonidos_generados() -> Path:
    """Carpeta de caché de los SFX sintetizados por FFmpeg (change ``doodle-sonidos``).

    A diferencia de :func:`carpeta_de_cache_de_voz` (por proyecto), esta
    caché es **global** a la instalación: el WAV de "pop" sale siempre del
    mismo comando de FFmpeg (ver :mod:`kota.core.sonidos`), sin variación por
    proyecto, así que no hay motivo para generarlo una vez por proyecto.
    Pura: compone el ``Path`` y no crea nada en disco (la crea quien escribe,
    ver :func:`kota.core.sonidos._obtener_cacheado`).
    """
    return raiz_de_datos() / _NOMBRE_CARPETA_SONIDOS_GENERADOS


def archivo_de_cache_de_voces() -> Path:
    """Ruta del catálogo de voces cacheado (change ``catalogo-de-voces-edge``).

    Global a la instalación (no por proyecto), mismo criterio que
    :func:`carpeta_de_sonidos_generados`: el catálogo de voces no varía entre
    proyectos, así que cachearlo una vez alcanza. Pura: compone el ``Path`` y
    no crea nada en disco (la crea quien escribe, en la capa de proveedores).
    """
    return raiz_de_datos() / _NOMBRE_ARCHIVO_CACHE_DE_VOCES


def archivo_de_secretos() -> Path:
    """Ruta del archivo de secretos.

    Vive dentro de la raíz de datos (por default, fuera del árbol del
    repositorio) para que ningún ``git add .`` pueda alcanzarlo. Este módulo
    solo define la ruta; no lee ni escribe secretos.
    """
    return raiz_de_datos() / _NOMBRE_ARCHIVO_SECRETOS
