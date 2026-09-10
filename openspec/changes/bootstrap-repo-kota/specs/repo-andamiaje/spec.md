# Repo Andamiaje Specification

## Purpose

Andamiaje mínimo y verificable para el repo `kota`: control de versiones sin fugas de secretos, layout de paquete Python, tooling de lint/test funcional, licencia y documentación base. No cubre lógica de dominio ni dependencias de runtime.

## Requirements

### Requirement: Git inicializado con `.gitignore` antes del primer contenido
El sistema MUST inicializar el repo git y commitear `.gitignore` antes de que cualquier otro archivo sea trackeado. El working tree MUST quedar limpio tras el primer commit, y `git ls-files` MUST NOT listar ningún archivo de las 4 familias ignoradas (Python: `__pycache__/`, `.venv/`, `*.egg-info/`, `build/`, `dist/`, `.pytest_cache/`, `.ruff_cache/`; datos de usuario: `proyectos/`, media de salida; secretos: `config.json`, `.env`, `*.key`; SO/editor).

#### Scenario: .gitignore es el primer contenido versionado
- GIVEN un directorio `kota` sin `.git/`
- WHEN se corre `git init` y se hace el primer commit
- THEN el commit inicial contiene `.gitignore` y ningún otro archivo de datos o secretos fue trackeado antes

#### Scenario: Working tree limpio tras el commit inicial
- GIVEN el commit inicial ya hecho
- WHEN se corre `git status`
- THEN no hay cambios pendientes ni archivos untracked relevantes (salvo artefactos esperados aún no creados)

#### Scenario: Ningún archivo ignorado quedó trackeado
- GIVEN el repo con `.gitignore` aplicado
- WHEN se corre `git ls-files`
- THEN ningún path coincide con las 4 familias del `.gitignore` (verificable con `git check-ignore` sobre cada patrón)

### Requirement: Estructura de paquete con subpaquetes explícitos
El sistema MUST crear `src/kota/{core,estilos,providers,api,web}/` como paquetes explícitos (cada uno con `__init__.py`), no namespace packages. Justificación: src-layout + empaquetado (setuptools/hatchling) y import estático explícito son más predecibles con `__init__.py`; namespace packages agregan ambigüedad sin beneficio en un repo mono-paquete de un solo dueño.

#### Scenario: Las 5 subcarpetas existen con `__init__.py`
- GIVEN el repo tras el bootstrap
- WHEN se inspecciona `src/kota/`
- THEN existen `core/`, `estilos/`, `providers/`, `api/`, `web/`, cada una con `__init__.py`, y `src/kota/__init__.py` en la raíz del paquete

#### Scenario: El paquete es importable vacío
- GIVEN el paquete instalado en modo editable
- WHEN se corre `python -c "import kota"`
- THEN el import sucede sin error, aunque los subpaquetes no tengan lógica todavía

### Requirement: `pyproject.toml` válido y funcional sin dependencias reales
El sistema MUST definir un `pyproject.toml` con `requires-python = ">=3.12"`, `dependencies = []`, y secciones `[tool.ruff]` y `[tool.pytest.ini_options]` operativas. `ruff check` y `pytest` MUST correr sin error de configuración (0 issues / "0 tests collected" son resultados válidos; un traceback de configuración no lo es).

#### Scenario: ruff corre sin error de config
- GIVEN el `pyproject.toml` del bootstrap
- WHEN se corre `ruff check .`
- THEN el comando termina con código de salida 0 (sin código que lintear no genera error)

#### Scenario: pytest corre sin error de config
- GIVEN el `pyproject.toml` del bootstrap
- WHEN se corre `pytest`
- THEN el comando reporta "0 tests collected" (o pasa el smoke test si existe) sin traceback de configuración

### Requirement: Licencia MIT presente
El sistema MUST incluir un archivo `LICENSE` en la raíz con el texto completo y válido de la licencia MIT, incluyendo año y titular del copyright.

#### Scenario: LICENSE es MIT completo
- GIVEN el archivo `LICENSE` en la raíz
- WHEN se compara su contenido contra el texto canónico MIT
- THEN coincide en estructura (permiso, copyright, disclaimer) sin texto de otra licencia mezclado

### Requirement: README de una pantalla
El sistema MUST incluir un `README.md` que quepa en una pantalla y contenga al menos: nombre del proyecto, una línea de qué es, y cómo se instala/corre (puede indicar "en construcción, ver PLAN.md" si todavía no hay nada ejecutable).

#### Scenario: README cubre lo mínimo
- GIVEN `README.md` en la raíz
- WHEN se lee su contenido
- THEN incluye nombre, descripción de una línea, y una sección de instalación/uso (aunque remita a PLAN.md)

### Requirement: Boceto migrado a `docs/` sin pérdida
El sistema MUST mover el contenido de `vd.md` a `docs/boceto-v0.1.md` preservando el contenido íntegro, y `vd.md` MUST NOT existir en la raíz tras el bootstrap.

#### Scenario: Contenido preservado en la nueva ubicación
- GIVEN el `vd.md` original antes del bootstrap
- WHEN se compara con `docs/boceto-v0.1.md` tras el bootstrap
- THEN el contenido es idéntico (sin pérdida ni resumen)

#### Scenario: vd.md ya no está en la raíz
- GIVEN el bootstrap completo
- WHEN se lista la raíz del repo
- THEN `vd.md` no existe

### Requirement: Límites de alcance respetados
El sistema MUST NOT instalar dependencias de runtime (Flask, Pydantic, imageio-ffmpeg u otras), MUST NOT escribir lógica de dominio dentro de `src/kota/core` (los `__init__.py` quedan vacíos o con un docstring), y MUST NOT modificar `~/videofacil` de ninguna forma.

#### Scenario: Sin dependencias de runtime
- GIVEN el `pyproject.toml` final
- WHEN se inspecciona `dependencies`
- THEN la lista está vacía (`[]`)

#### Scenario: `core` sin lógica de dominio
- GIVEN `src/kota/core/__init__.py`
- WHEN se inspecciona su contenido
- THEN no contiene funciones ni clases de negocio, solo vacío o docstring

#### Scenario: videofacil intacto
- GIVEN el directorio `~/videofacil` antes del bootstrap
- WHEN el bootstrap termina
- THEN no tiene ninguna modificación (ni lectura con side-effects, ni escritura)
