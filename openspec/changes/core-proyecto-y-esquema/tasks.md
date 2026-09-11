# Tasks: Núcleo de proyecto y esquema versionado

> La propuesta (`proposal.md`) ya está escrita y aprobada — decisiones D1-D8 y
> Requisitos 1-5. Este checklist no las repite, solo las implementa.

## Phase 1: Dependencia

- [x] 1.1 Agregar `dependencies = ["pydantic>=2.12,<3"]` a `pyproject.toml` (D3)
- [x] 1.2 Instalar/sincronizar el entorno con la nueva dependencia

## Phase 2: `kota.core.rutas` (Requisito 1, D1/D2)

- [x] 2.1 `raiz_de_datos()`: `KOTA_DATOS` (si está seteada y no vacía/blanco, con `expanduser()`) → default por SO
- [x] 2.2 Default por SO sin `platformdirs`: Windows `%LOCALAPPDATA%\Kota` (fallback `~/AppData/Local/Kota`), macOS `~/Library/Application Support/Kota`, resto `$XDG_DATA_HOME/kota` o `~/.local/share/kota`
- [x] 2.3 Resolución **sin cachear**: todo se lee de `os.environ`/`sys.platform` en cada llamada
- [x] 2.4 `carpeta_de_proyectos()` y `archivo_de_secretos()` (D8)
- [x] 2.5 `tests/test_rutas.py`: `KOTA_DATOS` seteada, no seteada (por SO, con `sys.platform` mockeado), vacía/blanco, `expanduser()`, nunca deriva de `__file__`

## Phase 3: `kota.core.archivos` (Requisito 2, D7)

- [x] 3.1 `escribir_json_atomico(ruta, datos)`: temporal oculto en la misma carpeta, `flush()` + `os.fsync()`, `os.replace()`, limpieza del temporal en `finally`
- [x] 3.2 `OSError` en la escritura → `ErrorDeSistema(codigo="escritura_fallida")`
- [x] 3.3 `leer_json(ruta)`: `OSError` → `ErrorDeSistema(codigo="lectura_fallida")`; `JSONDecodeError` → `ErrorDeUsuario(codigo="json_invalido")`
- [x] 3.4 `tests/test_archivos.py`: escritura exitosa, sin `.tmp` huérfano, fallo simulado no toca el original ni deja `.tmp`, lectura corrupta/inexistente

## Phase 4: `kota.core.esquema` (Requisito 3/4, D3-D6)

- [x] 4.1 Modelo `Proyecto` (Pydantic `BaseModel`, `extra="forbid"`): `schema_version`, `id`, `nombre`, `creado` (`datetime` UTC)
- [x] 4.2 `SCHEMA_VERSION = 1`
- [x] 4.3 `validar_id()` reutilizable: `[0-9a-f]{8}` → `ErrorDeUsuario(codigo="id_de_proyecto_invalido")`; usada en un `field_validator(mode="before")` para que `Proyecto(id=<inválido>)` levante `ErrorDeUsuario` directo (no envuelto en `ValidationError`)
- [x] 4.4 Validación de `nombre` no vacío tras `strip()` (extensión razonable, mismo patrón que `id`)
- [x] 4.5 `registrar_migracion(desde=N)`: decorador que registra en el registro global del proceso
- [x] 4.6 `migrar(datos, migraciones=None, version_objetivo=None)`: cadena de migraciones, con registro/objetivo inyectables para tests
- [x] 4.7 Reglas de `migrar()`: versión futura → `ErrorDeUsuario(proyecto_de_version_futura)`; sin migración registrada → `ErrorDeSistema(migracion_faltante)`; migración sin avance → `ErrorDeSistema(migracion_sin_avance)`
- [x] 4.8 `tests/test_esquema.py`: proyecto válido, id inválido (`../etc`, 7/9 chars, mayúsculas, no-hex, vacío, `None`) sin construir ruta, migración v0→v1 ficticia con registro inyectado, versión futura, migración faltante, migración sin avance, registro global no mutado

## Phase 5: `kota.core.proyecto` (Requisito 5, D5/D6)

- [x] 5.1 `carpeta_de_proyecto(id)`: valida el id antes de construir la ruta
- [x] 5.2 `crear(nombre)`: genera id (`uuid4().hex[:8]`), reintenta si la carpeta existe, crea subcarpetas, escribe el JSON inicial
- [x] 5.3 `guardar(proyecto)`: escritura atómica vía `kota.core.archivos`
- [x] 5.4 `cargar(id)`: `proyecto_inexistente` si no hay JSON; si `schema_version` es vieja, backup `proyecto.v{n}.bak` **antes** de escribir el migrado, nunca sobreescrito
- [x] 5.5 `listar()`: `[]` si la raíz no existe; ordena por `creado` descendente; omite (con warning logueado) carpetas con id inválido o JSON corrupto, sin fallar
- [x] 5.6 `tests/test_nucleo_proyecto.py`: crear→cargar, id inexistente, listar con raíz inexistente, listar omite JSON corrupto e id inválido, backup antes de migrar y no sobreescrito
    - Nombrado `test_nucleo_proyecto.py` (no `test_proyecto.py`): pytest en modo de import por defecto (sin `__init__.py` en `tests/` ni en `tests/caracterizacion_boceto/`) resuelve el nombre de módulo por basename, y colisionaba con `tests/caracterizacion_boceto/test_proyecto.py` (congelado, no se toca)

## Phase 6: Fixture compartida y verificación

- [x] 6.1 `tests/conftest.py`: fixture `kota_datos_tmp` (`monkeypatch.setenv("KOTA_DATOS", tmp_path)`), no autouse
- [x] 6.2 Confirmar que ningún test toca la raíz real (todos los que llaman `raiz_de_datos()`/`proyecto.*` usan `kota_datos_tmp` o mockean `sys.platform`+env sin crear nada)
- [x] 6.3 `ruff check .` en verde
- [x] 6.4 `ruff format --check .` en verde
- [x] 6.5 `pytest` en verde (incluye `tests/caracterizacion_boceto/`, sin tocarlo)

## Phase 7: Cierre

- [x] 7.1 Commit con mensaje descriptivo
- [x] 7.2 Marcar este checklist como completo
