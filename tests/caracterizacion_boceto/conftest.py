"""Hace importable el boceto de `videofacil` para los tests de caracterización.

Contexto: ningún test de esta carpeta ejercita código de `kota`. Todos importan,
tal cual está, el boceto funcional ubicado en `~/videofacil/motor/`
(fuera de este repositorio) para congelar su comportamiento ACTUAL antes de portarlo
a `src/kota/` en changes futuros. Ver el docstring de cada módulo `test_*.py` de esta
carpeta para el detalle de qué función de qué archivo del boceto se está documentando.

No se modifica ni un carácter de los archivos en `videofacil` (es de solo lectura):
acá solo se agrega su raíz a `sys.path` para poder hacer `from motor import ...`,
igual que hace la propia app del boceto (`videofacil/app.py`).

Esta carpeta es intrínsecamente local a esta máquina: el boceto vive fuera del
repositorio de `kota` y no se clona junto con él. Si `RUTA_BOCETO` no existe (por
ejemplo en CI, o en el checkout de otra persona), los tests de esta carpeta se
excluyen de la colección en vez de fallar, así `pytest` sigue pasando igual.
"""

import sys
from pathlib import Path

RUTA_BOCETO = Path.home() / "videofacil"

if RUTA_BOCETO.is_dir():
    ruta = str(RUTA_BOCETO)
    if ruta not in sys.path:
        sys.path.insert(0, ruta)
else:
    collect_ignore_glob = ["test_*.py"]
